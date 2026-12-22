# Organization structure and name folding: integration notes

**Built** 2026-12-20. How it works: [entities](../entities.md) (Organizations, steps 5–6),
[emblems](../emblems.md) (name proposals).

## What it adds
Fewer split organizations and a way to relate the rest: name keys fold possessives inside a name
(`Men's` = `Mens`), a trailing `team` and common short forms (`Univ.` = `University`); `resolve-entities`
suggests `sub_org_of` for organizations whose name starts with another's; possible duplicates show on the
existing entity's page as well as the new one's; obvious same-organization spellings merge automatically
(`Rowan U`, a unit with or without its parent's institution word); the org chart is editable (drag onto a
unit to move or merge, multi-select bar); emblem name proposals find an owner from the start of its
name and ignore a lone generic word.

## Requires in the target
Entity resolution with `entity_relationship_candidate` (and its `uq_entity_relationship_candidate_triple`
constraint), the organization page Suggestions panel, `entity_match` merge proposals with
`provisional_entity_id`, `pyselectors.domains.registrable_domain`, and emblems for the emblem part.

## Data model
None. `RelationshipCandidateMethod.NAME_PREFIX` is a new value in a non-native enum column (stored as the
name, fits `varchar(18)`).

## Files
- **Schemas:** `graph/entity_relationship.py`: `RelationshipCandidateMethod.NAME_PREFIX`.
- **Datastores:**
  - `postgres/utils.py` `normalize_name`: `_INNER_POSSESSIVE_RE`, `_ABBREVIATIONS`, `_GROUP_SUFFIXES`
    (`team`, dropped like a legal suffix). Tests in `tests/test_normalize_name.py`.
  - `base`/`postgres`/`elasticsearch` `entity_match.py`: `list_duplicates_of(entity_id)` (pending
    proposals with `provisional_name`).
  - `postgres/repositories/entity.py` `organization_suggestions` and `elasticsearch/repositories/organization.py`
    `suggestions`: also the `sub_org_of` suggestions whose unit is this organization.
  - `postgres/repositories/emblem.py`: `withdraw_pending(emblem_ids, keep=...)`.
- **Orchestration:**
  - New `org_structure.py` (`propose_org_structure`, `suggest_parents`, `same_organization_rule` /
    `merge_same_organizations`, which fold with `fold_entity` and record `auto_rule` on confirmed name-group
    matches), run from `resolution.py`'s
    link steps after email-domain suggestions. Tests: `tests/test_org_structure.py`.
  - `emblems.py`: `name_score` and the rewritten `_name_proposals`; `match_emblems` withdraws its stale
    proposals. Test in `tests/test_emblems.py`.
  - `rekey.py`: `mention`/`entity` scope by `dataset_ids`; entities with no display name skipped.
  - `family_links.py`: people with no display name skipped.
- **cipher-names:** `display.py` `pick_display_name` prefers, for organizations, the spelling that says the
  others in full (`_covers`, ignoring `The`, `Team`, legal forms).
- **Schemas:** `EntitySummary.is_provisional` (moved up from `EntitySearchResult`); Postgres
  `_SUMMARY_COLUMNS` and the ES organization `_summary` fill it.
- **Datastores:** `postgres/repositories/entity.py` `settle_parent_suggestions(entity_id, parent_id,
  reviewed_by=)`.
- **API:** `GET /entities/{id}/possible-duplicates`; `POST /organizations/{id}/sub-units` and
  `DELETE /organizations/{id}/parent` settle the unit's pending `sub_org_of` suggestions (the latter now
  takes the current user).
- **Frontend:**
  - `features/organizations`: `NamePrefixExplanation`, `OrganizationSuggestion` as a union keyed on
    `method`; `explainSuggestion` sentence; Suggestions panel **Part of** group, **Accept all** on
    Sub-organizations, the parent linked to its own page, no Sources button for name suggestions.
  - `features/entities`: `usePossibleDuplicates`, `PossibleDuplicates` list in `EntityMergePanel`.
  - `features/organizations/components/org-chart.tsx`: `OrgChartEdits` (drag-and-drop `DropMenu`,
    `SelectionBar`, checkboxes); the organization page wires `useAddSubUnits` / `useRemoveParent` /
    `useMergeEntities` and follows a merge of its own organization; `OrganizationSuggestions` takes
    `kind` (`structure` under the chart, `people` under People).
  - `features/entities/types.ts`: `EntitySummary.isProvisional`.
  - `features/emblems`: `OwnerPicker` `initialQuery` (the read name) on Unidentified and the owner panel.

## Order and checks
1. Copy the code; after the `normalize_name` change run `cipher rekey --names --name-keys` per dataset,
   then `cipher resolve-entities` (which now also writes the structure suggestions).
2. `cipher match-emblems` to refresh emblem proposals.
3. Check: "Rowan U" style names are merged with their rule shown beside the name; dragging a unit onto
   another offers Move under / Merge into; an organization page shows Sub-organizations suggestions with a "name starts with" sentence; an
   auto-created duplicate is listed on the existing organization's page.

## 12-21 additions

- Automatic same-organization merges also fold a state or country in brackets after the full name (`Rowan University (NJ)`
  = Rowan University; gazetteer country/admin1/region only, a city in brackets is left alone). Display-name coverage
  ignores everything from a `(`.
- `PostgresEntityRepository.move_people` + `POST /organizations/{id}/people/move` (`MovePeopleRequest`/`MovePeopleResult`).
- `relationship_evidence`: employment/membership evidence includes the organization's parent organizations.
- `PostgresMentionRelationshipRepository.promote_to_candidates(dataset_id=None, *, entity_ids=...)`; called after
  `resolve_match`, `resolve_matches_batch` (confirmed rows) and the `/entities/{id}/merge` route.
- Frontend: People table Move column / selection bar / draggable people, chart cards accept people drops.

## 12-21: short names and emblem boxes

- `org_structure.suggest_short_names`: an unresolved one-word name that is the first word of exactly one
  established organization's name (sub-organizations count as part of it) and of no verified person becomes a
  pending name-group suggestion in Resolve. Accepting a name-group suggestion now also sets each attached
  mention's `entity_type` to the entity's (person/organization/place only).
- Emblems: `PUT /emblems/{id}/box`, `POST /emblems`, `imageId` filter on `GET /emblems`, `Emblem.date_updated`
  (thumbnail URL carries it as `v=` past the immutable cache); `find-emblems` ends with `embed_drawn_boxes`.
  Frontend `features/emblems/components/emblem-regions.tsx` is a layer in `FileWorkspace`. No migration.

## 12-21: emblem and organization page review fixes

- `look_alike_groups` callers (`clusters`, `suggestions` in `repositories/emblem.py`) default to
  `LOOK_ALIKE_SIMILARITY = 0.95` (was 0.9, which chained social icons and plain shapes into one 21-image group).
- Frontend only, no migration:
  - Emblems: breadcrumb back to Organizations; wide 96px tiles so wordmarks are legible; neutral row borders;
    one "Reads … · looks like …" line.
  - Owner picker: the box stays empty, with matches for the read name listed under "Named like".
  - Organizations: emblem avatars on grid cards and a wider slot in the table; "Best match" sort while searching.
  - Chart cards say "N with sub-organizations"; the relationship graph uses `stagePadding: 80` so labels fit.

## 12-21: emblem review — separate, all decisions visible, boxes inside boxes

- Migration `0127_emblem_look_alike_group`: `emblem.look_alike_group` (nullable). `look_alike_groups` joins two
  emblems only when the values match; `POST /emblems/separate` gives the chosen emblems a new value,
  `POST /emblems/regroup` puts them back (undo). `EmblemSuggestion.match_ids` follow `emblems` order.
- `PostgresEmblemRepository.reject_inside`: called by `POST /emblems` and `PUT /emblems/{id}/box`; rejects
  (AUTOMATIC) the model's unassigned boxes ≥80% inside the analyst's box.
- Frontend: `features/emblems/components/emblem-group-grid.tsx` (tick images); Unidentified group panel;
  owner panel ticks copies; Suggestions rows show Accept / Wrong owner / Different owner… / Not an emblem;
  `useTextRegions` / `useEmblemRegions` take `onShow`; `file-workspace.tsx` keeps the layer turned on last on top
  (`PageBlocksControl.isOnTop`) for boxes of equal size. `components/box-layer.tsx` (12-21): the layer div sets
  no z-index and each box gets `zIndex = stackOf(box)` (21-29, smaller on top), so boxes of all layers stack
  together; draw surface / editor z-30, toolbars z-40; `LayerBox.icon` + `isDashed` (emblems: Shield, dashed).
- Text regions: `POST /files/{id}/text/blocks/merge` (`PageBlockMerge.indexes`, admin) →
  `correct_text.merge_blocks`: one box around them, lines in reading order, text unchanged (layout only).
  Frontend: **Merge** in a region's dialog, then click the other pieces and confirm in the toolbar.
- Check: separate two images of an Unidentified group, reload, they form their own row; Undo restores.
- Draw text on a file with no text: `correct_text.add_block` → `_first_block` stores the block as the file's text
  (every copy, `ocr_pages=[page]`, corrected, `has_text` labelled; consumers queued via `ocr._write`);
  `POST /files/{id}/text/blocks` only applies the OCR-text check when a text exists. Frontend: `useTextRegions`
  takes `isImage` (file workspace passes it), so admins get Text regions / Draw box on every image.
