# File type registry, schema examples and offline map: integration notes

**Built** 2026-12-28. How it works: the app's Documentation (Data, Schemas); [`assets/bootable`](../../../assets/bootable/README.md)
for the map on a drive.

## What it adds
Documentation lists every file type staging can identify, how it does so and which analytics read each. Schema tables
have an Example column. With a map file set, the map needs no internet.

## Requires in the target
The filetyper registry, the documentation pages ([docs-page.md](docs-page.md)), file range serving
([file-range-serving.md](file-range-serving.md)), the location map.

## Data model
None.

## Files
- schemas: `ingestion/file.py` (`Filetype`); `_base/base.py` serves `example` with camelCase keys; a
  `json_schema_extra` example on each documented model.
- API: `services/filetype_selection.py` (`registry_filetypes`), `GET /files/filetypes` (declared before `/files/{id}`),
  `GET /map/world.pmtiles` with `MAP_FILE` in `settings.py`. It is sent with
  `Cache-Control: no-store`: a browser holding pieces of an earlier map would otherwise be sent the whole new file.
- frontend: `features/docs/` (`filetype-registry.tsx`, `filetyping-steps.tsx`, `schema-table.tsx`, `lib/openapi.ts`);
  `features/locations/lib/offline-map.ts`, `style-store.ts`; `public/map/` (fonts and icons); packages `pmtiles` and
  `@protomaps/basemaps`; `NEXT_PUBLIC_MAP_FILE_URL`, read at **build** time. Set: Map, Light and Dark come from the file
  and Satellite is hidden. Unset: nothing changes.
- drive: `assets/bootable/cipher/fetch-map.sh` downloads the world (about 141 GB) and resumes.

## Tests
`api/tests/test_filetypes_and_map.py`, `test_schema_examples.py` (schemas and api).
