# Location shapes, parts and selectors: integration notes

**Built** 2026-12-15. How it works: [ontology](../ontology.md) (Locations), [glossary](../glossary.md)
(location shape / location part / location selector).

## What it adds
A location is any GeoJSON shape (point, route, area): `geo_json` is the main field and lat/lon are
derived from it. A route or area can have ordered parts (child locations, no timestamps needed). A
location can name the selector observed there (phone, IMEI) without being in the graph, and there is a new
`cell_tower` source. The map draws routes and areas and numbers a selected location's parts; the person
dossier lists the locations seen for the person's selectors and links to the map filtered to them.

## Requires in the target
The standalone PostGIS `location` table (`geom` GEOMETRY 4326, `geo_json` on the schema,
`geojson-pydantic` + `shapely` + `geoalchemy2`), the `SelectorType` enum, and the `cipher-locations`
Elasticsearch projection if the target reads from Elasticsearch.

## Data model
Migration `0101_location_parts_selector`:
- `location.parent_id` (FK `location.id`, `ON DELETE CASCADE`, indexed), `sequence` int,
  `selector_type` varchar(32) (non-native enum: stores NAMES such as `IMEI`), `selector_value` varchar.
- `ix_location_selector` on `(selector_type, selector_value, date_recorded) WHERE selector_value IS NOT NULL`.
- `uq_location_file_source` rebuilt with `WHERE source <> 'COORDINATE_MENTION' AND parent_id IS NULL`
  (parts are exempt).
- `LocationSource.CELL_TOWER` (stored `CELL_TOWER`; fits the existing column width).

## Files
- schemas `graph/location.py`: `parent_id`, `sequence`, `selector_type`, `selector_value` on
  `LocationBase`; `LocationCreate.children` (write-only, list order = sequence); `geo_json`,
  `selector_*` on `LocationUpdate`; `LocationQuery.parent_id`. `graph/ontology.py`: `CELL_TOWER`.
- datastores `postgres/geo.py`: `geojson_to_geom` forces 2D; new `representative_point`.
- `postgres/tables/location.py`: the columns + indexes, `FILE_SOURCE_UNIQUE_WHERE` (shared with the upsert).
- `postgres/repositories/location.py`: `with_shape` (geo_json → geom + derived lat/lon/altitude, else
  lat/lon → point), `_tree_rows`/`_child_rows` (parts in order, inheriting file/dataset/source/selector
  when unset); `add_location`, `replace_file_locations`, `upsert_file_locations` (RETURNING ids,
  replaces parts) write trees; `query_locations` returns top-level rows, or a parent's parts by sequence;
  `update_location` accepts `geo_json`.
- `postgres/repositories/entity.py`: location detail create/update use `with_shape` (drops the copy of
  the old logic; drops `children`).
- `elasticsearch/repositories/location.py`: `sequence` mapped integer; `parent_id` filter, `must_not exists
  parent_id` for top level, sequence sort for parts.
- schemas `graph/location.py`: `LocationSelector` + `LocationQuery.selectors` (None = no filter, [] =
  matches nothing); `graph/selector.py`: `OwnedSelector.selector_type` + `normalized_value`.
- datastores: `count_locations` on the base, Postgres and Elasticsearch location repositories; both build
  their filters in one place (`_query_filters` / `_query`). `owned_selectors` (Postgres joins `selector`;
  Elasticsearch reads `selector_type` + `search.selector_value` from the entity docs) fills the new fields.
- API `routes/locations.py`: `entity_selectors()` helper; `parentId` and `entityId` query params; feature
  properties are `loc.model_dump(mode="json", by_alias=True, include=_FEATURE_PROPERTIES)` plus `imageId`
  (the hand-built dict bypassed pydantic, so multi-word enum values like `device_gps` went out snake_case).
  `routes/entities.py`: `GET /entities/{id}/locations` -> `PaginatedLocationsResponse`.
- frontend `features/locations/`: `types.ts` (`cellTower`, new properties, any GeoJSON geometry,
  `LocationFilters.entityId`, `Location`/`PaginatedLocations`); `api.ts` (`useLocationParts`,
  `useEntityLocations`, `entityId` param); `lib/category-icons.tsx` (`cellTower`; source lookups use the camelCase
  value as sent instead of lowercasing it, which also fixes the grey icons of `deviceGps` / `coordinateMention`);
  `components/locations-map.tsx` (`shapes` source with `shape-fill` / `shape-line` / invisible wide
  `shape-hit` layers, `parts` source with numbered badges, bounds over any geometry);
  `location-detail-panel.tsx` (selector row, numbered parts list, "Part n of N" back);
  `locations-controls.tsx` ("Seen for the selectors of" chip); new `entity-locations-section.tsx`.
- `app/(app)/locations/page.tsx` reads `?entityId=` (`usePageSearchParams`), keeps the whole route while a
  part is open; `app/(app)/persons/[id]/page.tsx` renders `EntityLocationsSection` after Events.

## Order
1. Schema + enum. 2. Table + migration, apply. 3. geo.py + location repository + entity repository.
4. Elasticsearch repository, then re-project `cipher-locations` if used. 5. API route. 6. Frontend types.

## Check it works
Person page of an entity owning an IMEI with cell-tower locations: a Locations section (newest first,
paged by 5) and "Open on the map" → `/locations?entityId=…` shows only those, routes as lines; clicking a
route opens its parts, numbered on the map.

Create a dataset, add a `LocationCreate` with a LineString `geo_json`, `source=cell_tower`, an
IMEI selector and three `children` (point, polygon, point, no dates): `GET /locations?parentId=<id>`
returns three features in order 0-2 with the parent's source and selector; `GET /locations` returns
only the route; deleting the route removes all four rows; upserting the same file twice leaves 1 + 3 rows.

## Gotchas
- `geom` is 2D: a 3D GeoJSON point keeps its altitude in `altitude`; per-vertex altitudes of a 3D
  route are dropped.
- Children inherit only fields they didn't set (`model_fields_set`), so `source` must not be read from
  the default `name_mention` on a child.
- Normalize `selector_value` with pyselectors before writing; the repository stores it as given.
- A `has_selector` edge must carry `dataset_ids` (row-level security filters on it) or the person's
  selectors, and so their locations, stay hidden.
- Locations reach a person only through `has_selector` edges; an unlinked selector's locations show on
  the map but on no dossier.
