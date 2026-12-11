# Relationship evidence: integration notes

**Built** 2026-12-06. How it works: [entities.md](../entities.md) §3 ("Evidence"); background:
[proposals/knowledge-model.md](../proposals/knowledge-model.md) §1.

## What it adds

Every relationship lists what it rests on (emails, text spans, a name and address in the same header
or contact card, table rows, shared photos, accepted suggestions, the analyst who added it), newest
first, with the file opening in place. Nothing is copied onto the edge: evidence is looked up from
the relationship's type and its two ends. Only the analyst is stored.

## Requires in the target

`entity_relationship`, `mention` (with `field_path`, `entity_attribute`, `start_offset`),
`mention_relationship`, `entity_relationship_candidate`, `image`, `file`, `extracted_text`,
`"user"`; `has_selector` edges from persons to selectors; `CurrentUserDep`; frontend
`EntityMentionText` and `useFile`. Evidence kinds whose source table is missing can be dropped from
the UNION.

## Data model

`0075_relationship_reviewer.py`:
- `entity_relationship.reviewed_by` (FK `user.id`, ON DELETE SET NULL), `date_reviewed`.
- Rebuilds `ix_entity_relationship_candidate_pending` with `status = 'PENDING'` (it was `'pending'`,
  so the partial index matched nothing). Check the target for the same bug.

## Files

**Schemas**: `graph/entity_relationship.py`: `EntityRelationship.reviewed_by/date_reviewed`; new
`RelationshipEvidenceKind`, `RelationshipEvidenceParameters` (src/dst entity id, type, page, limit ≤ 100),
`RelationshipEvidence`, `PaginatedRelationshipEvidence`.

**Datastores**
- new `postgres/repositories/relationship_evidence.py`: one `WITH evidence AS (… UNION ALL …)` from
  per-kind SQL branches, `_detail()` labels, `relationship_evidence()`; for communication types and a
  person's `member_of` a group, each end also stands for the selectors it owns.
- `tables/entity_relationship.py` (columns), `tables/entity_relationship_candidate.py` (index).
- `repositories/graph.py`: `upsert_relationship(..., reviewed_by=)`, `update_relationship(..., reviewed_by=)`,
  `relationship_evidence()`.
- `repositories/mention_relationship.py`, `name_suggestion.py`, `entity_relationship_candidate.py`
  (on accept / confirm) and `group.py` (`create_group(..., reviewed_by=)`): set `reviewed_by` + `date_reviewed`.

**API**
- `routes/graph.py`: `GET /graph/relationships/evidence`; `update_relationship` passes the user.
- `routes/entities.py`: `create_group`, `attach_selector`, `link_selector`,
  `create_entity_relationship` take `CurrentUserDep` and pass `reviewed_by=user.id`.

**Frontend**
- new `features/graph/components/relationship-evidence.tsx` (`RelationshipEvidenceList`),
  new `features/graph/hooks/use-relationship-evidence.ts` (infinite query).
- `features/graph/types.ts`, `features/graph/api.ts` (`relationshipEvidence`),
  `features/entities/types.ts` (`reviewedBy`, `dateReviewed`).
- `features/graph/components/edge-inspector.tsx`: Evidence section per relationship.
- `features/entities/components/entity-relationships.tsx`: `RelatedRow` with a "Show evidence" chevron.

**Docs**: `docs/entities.md` §3, `docs/glossary.md` ("relationship evidence").

## Order

1. Migration, table columns, schemas.
2. `relationship_evidence.py` + `graph.py` method + route. Check with a request.
3. `reviewed_by` on every writer + `CurrentUserDep` on the routes.
4. Frontend list, then the two places it shows.

## Check it works

- `GET /graph/relationships/evidence?srcEntityId=<person>&dstEntityId=<address>&relationshipType=hasSelector`
  returns `sameField` rows labelled "email header".
- An `emailed` edge with thousands of emails answers in well under a second.
- Accepting a suggestion sets `entity_relationship.reviewed_by` to your user.

## Gotchas

- Enum columns store **names**: SQL uses `'HAS_SELECTOR'`, `'CONFIRMED'`, `'MANUAL'`, upper case.
- Keep the email branch as two `MATERIALIZED` CTEs hash-joined; the planner's nested loop was
  4.7 s → 135 ms on an edge with 2,552 emails.
- `reviewed_by` comes from the session, never the request body.
