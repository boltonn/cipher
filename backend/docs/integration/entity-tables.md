# Entity tables (one record per thing): integration notes

**Built** 2026-12-06. How it works: [entities.md](../entities.md) §1 ("The shape", "Merging").
Reasoning: [proposals/entity-tables.md](../proposals/entity-tables.md). Vehicles are their own note:
[vehicles-and-plates.md](vehicles-and-plates.md).

## What it adds

`entity` holds everything every type shares; detail tables hold only a type's own fields and always
exist with their entity. "Auto-created" is a stored flag. One merge (`fold_entity`) serves every type
and asks an analyst to choose when two people's date of birth or sex differ. Phone selectors written
with and without a country code find each other.

## Requires in the target

- `entity` with `display_name`, `aliases`, `tags`, `notes`, `source`, `is_verified`, `person_id`,
  `location_id`; detail tables `person`, `organization`, `selector`, `entity_group`; `entity_name_key`.
- `repositories/_merge.py` (`repoint_entity_references`, `fold_entity`), `repositories/person.py`.
- Row-level security (`tables/access.py`, `access_sql()`) and change triggers (`tables/changes.py`).
- If the target's `person` table doesn't duplicate entity columns, skip the column moves in step 1.

## Data model

`0078_entity_tables.py`, in this order (a data migration; back up `person`, `organization`, `entity`,
`entity_name_key` first):

1. `entity.is_provisional` (bool, default false) + partial index `ix_entity_provisional`; backfilled
   with the old rule (person/organization/location, `source <> 'MANUAL'`, no `person_id` / `location_id`).
2. A `person` row without an entity gets one (keyed into `entity_name_key`).
3. Person `notes` / `aliases` / `tags` / `is_verified` merged onto the entity; then `person.name`,
   `aliases`, `notes`, `tags`, `is_verified`, `source` dropped (and their indexes), and
   `organization.aliases` dropped.
4. Empty `person` rows for every person entity (`entity.person_id = id`), empty `organization` rows
   for every organization entity.
5. `person.id` → `entity.id` FK, ON DELETE CASCADE.
6. `ix_selector_phone_suffix` on `reverse(normalized_value) text_pattern_ops WHERE selector_type = 'PHONE'`.
7. Re-run `access_sql()` (the dataset-detach trigger now uses `is_provisional`).

`0077_pending_indexes.py` (see [fixes.md](fixes.md)) comes before it here but is independent.

## Files

**Schemas**
- `graph/entity.py`: `Entity.is_provisional` is a stored field (was a computed property);
  `EntityMergeRequest.choices`.
- `identity/person.py`: `PersonMerge.choices`, `merge_choices()`,
  `PersonSearchParameters.include_provisional`. The `Person` API shape is unchanged.
- `graph/organization.py`: `aliases` removed.
- `_base/exceptions.py`: `MergeConflictError(conflicts)`.

**Utils / API plumbing**: `cipher-utils` `middleware/exceptions.py` `merge_conflict_handler` (409,
`code: mergeConflict`, `conflicts: [{field, targetValue, sourceValue}]`, `ErrorCode.MERGE_CONFLICT`),
exported from `middleware/__init__.py`, registered in `backend/.../main.py`.

**Datastores**
- `tables/entity.py`: `is_provisional`; `is_canonical_entity()` = `not is_provisional`.
- `tables/person.py`: only `id` (FK entity), `date_of_birth`, `sex`, dates. `tables/organization.py`:
  no `aliases`. `tables/selector.py`: phone suffix index.
- `repositories/_merge.py`: `fold_entity(..., choices, keep_target_on_conflict)` with the person step
  (`_person_values`, `_move_faces`), display name taken from the source when the target is unnamed.
- `repositories/person.py`: rewritten over `entity JOIN person` (`person_from_rows`); `add_person`
  creates both rows; `merge_persons` calls `fold_entity`; `delete_person` deletes the entity.
- `repositories/entity.py`: `create_entity` sets `is_provisional` and creates the person /
  organization row; `promote_entity` clears the flag; `retype_entity` swaps detail rows;
  `merge_entities(..., choices)`; `same_phone()`; `upsert_person_entity` / `delete_person_entity` removed.
- `repositories/face.py`: names and review state from `entity`.
- `repositories/tag.py`: person tag mirror removed. `repositories/name_suggestion.py`,
  `tables/access.py`: the old inline rule replaced by `is_provisional`.
- Elasticsearch: `repositories/person.py` (documents from `entity JOIN person`, `search.is_provisional`),
  `face.py`, `entity.py`, `entity_match.py` (`is_canonical` from the flag).

**Pipelines**: `cluster_faces.py` (no separate entity upsert), `resolve_entities.py`,
`extract_signatures.py` (flag instead of the inline rule).

**API**: `routes/persons.py` (no entity sync calls; merge passes `choices`),
`routes/entities.py` (merge `choices`, `GET /entities/{id}/same-phone`), `agent/tools.py` (`_is_curated`).

**Frontend**
- new `features/persons/components/merge-conflict-choices.tsx`; used by `merge-person-dialog.tsx`
  and `merge-persons-dialog.tsx`; `features/persons/api.ts` + `hooks/use-persons.ts` send `choices`;
  `lib/api-errors.ts` `mergeConflict`.
- "Has a person page" is `entityType === "person" && !isProvisional` (was `personId`):
  `app/(app)/entities/[id]/page.tsx`, `features/graph/components/node-inspector.tsx`,
  `features/search/components/search-filters-bar.tsx`, `features/entities/components/edit-entity-dialog.tsx`.
- new `features/entities/components/same-phone.tsx`, `useSamePhone`, `entitiesService.getSamePhone`.

## Order

1. Schemas, exceptions, the 409 handler.
2. Table models + migration 0078 (on a backed-up DB). Check the invariants below.
3. `_merge.py`, then the person, entity, face, tag repositories; then Elasticsearch read models.
4. Pipelines and routes; restart the API; rebuild the Elasticsearch person/face/entity indexes if used.
5. Frontend.

## Check it works

```sql
SELECT count(*) FROM entity e WHERE entity_type = 'PERSON' AND NOT EXISTS (SELECT 1 FROM person p WHERE p.id = e.id); -- 0
SELECT count(*) FROM person p WHERE NOT EXISTS (SELECT 1 FROM entity e WHERE e.id = p.id); -- 0
SELECT count(*) FROM entity e WHERE entity_type = 'ORGANIZATION' AND NOT EXISTS (SELECT 1 FROM organization o WHERE o.entity_id = e.id); -- 0
```

- `GET /persons` returns the same people as before; `includeProvisional=true` adds auto-created ones.
- Two test persons with different dates of birth: `POST /persons/{a}/merge {sourceId: b}` → 409
  `mergeConflict`; with `choices: {dateOfBirth: ...}` → 200 and `b` is gone (entity and person row).
- Retype an auto-created organization to person and back: the detail rows swap.

## Gotchas

- Run code and migration together: old code writing person entities without person rows breaks the
  invariant, and old code reading `person.name` fails.
- `is_provisional` was inferred in several raw SQL strings; grep the target for
  `person_id IS NULL AND location_id IS NULL` and `source <> 'MANUAL'`.
- Unnamed face clusters have `entity.display_name` NULL (migration 0106 removed the old `'Unnamed Person'`
  placeholder); the API shows `name: null` / `displayName: null`. Text for people (agent answers, labels) goes
  through `entity_label()` (backend) / `entityLabel()` (frontend `features/entities/lib/entity-label.ts`).
- Frontend code that used `personId` to mean "has a person page" must use `isProvisional` now: every
  person entity has a `personId`.
