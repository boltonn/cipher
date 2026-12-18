# Vehicles and license plates: integration notes

Plates are reviewed and drawn on the photo: [region-boxes.md](region-boxes.md).

**Built** 2026-12-06. How it works: [entities.md](../entities.md) §1 (vehicle detail),
[ontology.md](../ontology.md) (`vehicle`, `uses`), [analytics/pyalpr/README.md](../../analytics/pyalpr/README.md).

## What it adds

- `vehicle` entity type with a `vehicle` detail table (make, model, year, colour, body type, VIN);
  a vehicle `has_selector` its `license_plate`; people and organizations `own` or `use` it.
- `pyalpr` and `cipher detect-plates`: plates on vehicles in photos become `license_plate` selector
  mentions on the image (confident reads resolved to the selector; the rest unresolved suggestions).
  Vehicles are not created automatically.

## Requires in the target

- [entity-tables.md](entity-tables.md) (detail rows always created; `_DETAIL_TABLE`).
- `SelectorType.LICENSE_PLATE` and pyselectors' `normalize_license_plate` / `_v_license_plate`.
- The enrichment framework (`EnrichmentType`, estimation, request params, `record_run`,
  `ensure_stage_env`), `image` rows keyed by sha256, `MentionedType.IMAGE` with `bounding_box`.
- Model files: Ultralytics YOLO26 (`yolo26s.pt`), open-image-models `yolo-v9-t-384-license-plates-end2end.onnx`,
  fast-plate-ocr `cct_s_v2_global.onnx` + config (here under `~/models/blackbox`, shared with blackbox).
  Download URLs are in the pyalpr README.

## Data model

`0079_vehicle.py`: table `vehicle` (`entity_id` PK → `entity.id` cascade, `make`, `model`, `year`,
`color`, `body_type`, `vin` (17, indexed), dates); `access_sql()` re-run (adds its row-level security
policy), its `date_updated` touch trigger and the `vehicle → entity` parent touch. `EntityType` and
`RelationshipType` are non-native enums: `VEHICLE` and `USES` need no migration.

## Files

**Schemas**: `graph/ontology.py` (`EntityType.VEHICLE`, `GraphNodeType.VEHICLE`, `RelationshipType.USES`,
the vehicle `TypeSpec`, `has_selector` / `owns` endpoints, examples), new `graph/vehicle.py`
(`VehicleUpdate`, `Vehicle`), `ingestion/enrichment.py` (`PLATE_DETECTION` + prerequisite),
`ingestion/estimation.py` (device-selectable, order, eligible groups, unit), `ingestion/dataset_request.py`
(`PlateDetectionParams`, command `detect-plates`), `ingestion/run_plan.py` (GPU step).

**Datastores**: new `tables/vehicle.py` (+ `tables/__init__.py`), `tables/access.py` (`vehicle`
policy), `tables/changes.py` (change column + parent touch), `repositories/entity.py`
(`_DETAIL_TABLE`, vehicle row in `create_entity`, `update_detail` accepts `VehicleUpdate`).

**API**: `routes/entities.py` (`_DETAIL_UPDATE_MODEL[VEHICLE]`).

**Analytics**: new `analytics/pyalpr` (workspace member): `settings.py` (`PYALPR__*`), `filters.py`
(vehicle classes, plate-on-vehicle, plate shape, close-up, text confidence), `reader.py` (`PlateFinder`),
`tests/test_filters.py`, README.

**Pipelines**: `pyproject.toml` extra `plate-detection = ["pyalpr[cuda]", "pyselectors"]` + source;
new `detect_plates.py`; `cli.py` `detect-plates` (`--device`, `--min-image-side`, `--limit`).

**Frontend**: `features/entities/types.ts` (`vehicle` type, vehicle detail fields),
`components/entity-type-meta.tsx` (CarFront, slate), `features/graph/lib/node-glyphs.ts`,
`components/edit-entity-dialog.tsx` (vehicle fields), `app/(app)/entities/[id]/page.tsx` (vehicle detail),
`features/datasets/request-types.ts` + `components/enrichment-pipeline.tsx` (`plateDetection`).

**Docs**: `cli.md`, `running-analytics.md`, `ontology.md`, `entities.md`, `glossary.md`.

## Config, services, dependencies

`ultralytics`, `open-image-models`, `fast-plate-ocr[onnx]` (`[onnx-gpu]` with the `cuda` extra),
`pydantic-settings`. `uv lock` after adding the workspace member. Models are local files only.

## Order

1. Ontology + `vehicle` table/migration + detail wiring; create a vehicle in a test dataset.
2. `pyalpr` package; run its tests and a few photos through `PlateFinder`.
3. Enrichment registration, `detect_plates.py`, CLI; run on a test dataset with `--limit`.
4. Frontend.

## Check it works

- Ontology API lists `vehicle` and `uses`; a vehicle entity has a `vehicle` row; PATCH detail saves.
- On sample photos here: a UK car → `H786POJ` and a Ukrainian truck → `AB9587BO` resolved to
  selectors; a close-up of a car's rear → unresolved suggestion; a plate-only crop and a chart → nothing.

## Gotchas

- The OCR's region guess is unreliable (the UK plate came back "Germany"); it is kept as context only.
- The OCR model reads Latin plates; non-Latin characters (a Chinese province character) are dropped.
- Precision is not measured: label a `--limit` sample before a full run and tune `PYALPR__CONFIDENT`.
- pyselectors has no per-country plate formats yet.
