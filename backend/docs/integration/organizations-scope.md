# Organizations list, dataset scope, edge-only hierarchy, org tags and country codes: integration notes

**Built** 2026-12-14. How it works: the organization pages (`/organizations`, `/organizations/[id]`).

## What it adds
The organizations list is scoped by the shared dataset picker and shows hierarchy: by default only
top-level organizations (no parent unit in the selected datasets), each with its direct sub-organization count. It also
has tags / country / Verified only filters, a sort menu and a card/table toggle. Cards and rows can be selected
and put under one parent at once ("Make sub-organizations of…"). The organization page (org chart, people table,
suggestions) is limited to the selected datasets too. An organization's parent is its one `sub_org_of` edge;
`organization.parent_id` no longer exists.

## Requires in the target
The organization structure layer (`sub_org_of` edges, the per-organization structure routes, `OrgChart`),
`entity.dataset_ids` / `entity_relationship.dataset_ids` (dataset access), the shared `useSelectedDatasets` /
`useDatasetScope` hooks and `DatasetSelect`, `useGridSelection` + `SelectionBar`, and `EntityPicker`.

## Data model
`0096_org_tags_country_codes`: each `organization.category` becomes an entity tag (plus a `tag_definition`
"Kind of organization: ..."), the column and `ix_organization_category` are dropped; `location.country`,
`organization.country`, `person.nationalities` and nationality mentions' `normalized_value` are rewritten as
ISO alpha-2 with `cipher.places.country_code` (unrecognised values left alone). Needs `cipher-places` importable
where migrations run.

`0097_sub_org_of_edge_only`: inserts a manual `sub_org_of` edge (in the unit's datasets) for any
`organization.parent_id` that lacked one, then drops `ix_organization_parent_id` and the column. Downgrade
re-adds the column filled from the edges. It takes a lock on `entity` (foreign key), so run it while no
long pipeline (e.g. `resolve-entities`) holds a transaction open.

## Files
- **schemas** `graph/entity.py`: `EntitySearchParameters.is_top_level` (True = no `sub_org_of` parent within
  `dataset_ids`, False = only units); `EntityListItem.sub_unit_count`. `graph/organization.py`:
  `OrganizationPeopleParameters.dataset_ids`.
- **datastores** `base/entity.py`: `scope_tree()` (keeps in-scope units plus every unit above one, the opened
  unit and the root); `organization_tree` / `organization_suggestions` take `dataset_ids`.
  `postgres/repositories/entity.py`: `_sub_org_links()` (confirmed `sub_org_of` links, both units in scope),
  `_edge_in_datasets()` (edge's `dataset_ids` overlap, or an analyst-made edge with none on a person in scope);
  `list_entities` applies `is_top_level`; `_list_page` fills `sub_unit_count` for organization lists;
  `_person_org_edges`, `organization_tree`, `organization_people` (mention/file counts too) and
  `organization_suggestions` (`candidate.dataset_id`) take the scope.
  `elasticsearch/repositories/organization.py`: `sub_org_links()` and the same scoping in Python;
  `elasticsearch/repositories/entity.py`: `is_top_level` as an `ids` filter / must_not, `sub_unit_count`.
- **API** new `routes/organizations.py` (router `/organizations`, registered in `main.py`) holds every
  per-organization route, moved from `/entities/{id}/structure/*`: `GET /organizations/{id}/structure`, `/tree`,
  `/people`, `/suggestions`, `/name-suggestions`. `datasetIds` query param (`_ScopeDatasetIds`) on tree,
  suggestions and name-suggestions; people reads it from its params. All go
  through `access.scope()`.
- **tests** `api/tests/test_postgres_elasticsearch_match.py`: parity for `is_top_level` and the scoped tree, suggestions
  and people.
- **frontend** `app/(app)/organizations/page.tsx` (rewritten); new
  `features/organizations/components/organization-filters.tsx` and `organizations-table.tsx`;
  `features/organizations/{api.ts,hooks/use-organization.ts,types.ts}` take `datasetIds`;
  `organization-suggestions.tsx` takes a `datasetIds` prop; `app/(app)/organizations/[id]/page.tsx` adds
  `DatasetSelect` and passes the scope; `entities-table.tsx` exports `SortHead`; `entities/types.ts` adds
  `isTopLevel` and `subUnitCount`.

## Category -> tags, countries
- **cipher-places** `countries.py` (new): `country_code()` (any printed form -> alpha-2, cached gazetteer) and
  `countries()` (one place per code); `Gazetteer.places(kind=)`; `address.py` `ParsedAddress.country` is `US`.
- **schemas** `category` removed from `OrganizationBase` / `OrganizationUpdate` / `EntitySearchParameters`;
  `OrganizationTreeNode.tags` replaces `category`; `location.Country`; person nationalities documented as alpha-2.
- **datastores** org table loses `category`; PG list filter and tree, ES entity projection (`search.category`)
  and ES tree drop it.
- **API** `GET /locations/countries`; `utils.stored_country()` (422 on an unknown country) applied in
  `PATCH /entities/{id}/detail`, `PATCH /locations/{id}`, `PATCH /persons/{id}` (nationalities).
- **pipelines** `identity_document_records.claims` stores nationality as alpha-2 (ICAO-only codes kept).
- **scripts** `seed_org_chart_demo.py` tags units instead of setting category.
- **frontend** new `features/locations/components/country-select.tsx` (`CountrySelect`, single or `multiple`,
  `useCountryName`), `useCountries` in `features/locations/api.ts`, new `features/tags/components/tag-filter.tsx`;
  country inputs replaced in `edit-entity-dialog.tsx`, `entity-search-filters.tsx`, `organization-filters.tsx`,
  `edit-person-dialog.tsx` (nationalities); names shown on the entity page, organization page and attribute tiles
  (`entity-attribute-values.tsx`); category field and filter replaced by tags; `org-chart.tsx` shows a unit's tags;
  `ontology-reference.tsx` wording. The organizations filter row is tags, country and Verified only.

## Edge-only hierarchy, "Make sub-organizations of…"
- **schemas** `graph/organization.py`: `parent_id` removed from `OrganizationBase` / `OrganizationUpdate`; new
  `SubUnitsRequest` (`unit_ids`, 1-500), `SubUnitsResult` (`moved`, `skipped[{entity_id, reason}]`).
  `graph/ontology.py` organization and `sub_org_of` descriptions say the edge is the only record.
- **datastores** `tables/organization.py` loses `parent_id`. `postgres/repositories/entity.py`:
  `set_organization_parent(entity_id, parent_id, *, reviewed_by=None)` validates (both organizations, not
  itself, parent not below it -- `_check_parent` walks `sub_org_of` edges), replaces the unit's one
  `sub_org_of` edge with a manual one carrying the unit's `dataset_id` / `dataset_ids` and reviewer, and
  commits; `update_detail` no longer touches the hierarchy. Callers pass the reviewer:
  `entity_relationship_candidate.resolve`, `mention_relationship.accept`, `name_suggestion.accept`, the
  relationship POST route.
- **API** `routes/organizations.py`: `POST /organizations/{id}/sub-units` `{unitIds}` (each becomes a unit of `{id}`;
  ones that can't are returned in `skipped` with the reason) and `DELETE /organizations/{id}/parent` (204).
- **frontend** `features/organizations/{api.ts,hooks/use-organization.ts,types.ts}`: per-organization calls go to `/organizations` (`organizationsURL`); `addSubUnits`,
  `removeParent`, `useAddSubUnits`, `useRemoveParent`, `SubUnitsResult`; new
  `components/make-sub-units-dialog.tsx` (`MakeSubUnitsDialog`: picked units + parent `EntityPicker`);
  `organizations-table.tsx` row checkboxes (shift-click ranges); `app/(app)/organizations/page.tsx` card
  checkboxes, `SelectionBar` with "Make sub-organizations of…" (selection clears on any filter/page change);
  `edit-entity-dialog.tsx` reads the current parent from `useOrganizationStructure` and saves through the two
  new calls; `EntityDetail.parentId` removed.

## Config, services, dependencies
None.

## Order
1. Schemas + datastores + routes; run the contract test.
2. Frontend types/api/hooks, then the two pages.

## Check it works
- `GET /entities?entityType=organization&isTopLevel=true&datasetIds=<id>`: no row is a unit of another
  organization in that dataset; parents carry `subUnitCount`.
- `GET /organizations/<org>/tree?datasetIds=<id>`: only units in that dataset and the ones above them.
- `/organizations`: picker, filters, "Top level only" and the card/table toggle; `/organizations/<id>`: the
  chart and people change with the picker.
- Search a name in table view, tick rows, "Make sub-organizations of…", pick a parent: the rows leave the top-level
  list, the parent's count rises, and choosing the parent's own unit as its parent is reported as skipped.

## Gotchas
- An empty selection means all accessible datasets (the picker shows "All datasets"), unlike the Entities page.
- Rebuild the Elasticsearch `entities` index after porting (`cipher sync-search --index entities --rebuild`): the
  mapping lost `search.category`, and old indexes that dynamically mapped `search.detail` reject pre-1970 dates.
- Hierarchy scoping follows the units' datasets, never the edge's (older manual edges have empty `dataset_ids`).
- Putting a unit under a new parent replaces its old one; nothing asks first.
- Name suggestions (`/organizations/{id}/name-suggestions`): `base/name_suggestion.rows_for_units()` drops
  rows outside the organization's units right after the guesses are read, before the per-row lookups
  (Postgres and Elasticsearch both use it); `assemble_suggestions` still filters exactly. Unresolved-mention
  counts come from `name_group.mention_count`, not a `count(*)` over `mention` (2.5-60 s -> 0.4 s on enron).
