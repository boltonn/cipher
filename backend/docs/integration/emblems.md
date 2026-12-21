# Emblems: integration notes

## What it adds
Logos, crests and seals found among a dataset's images (`find-emblems`), owner proposals for them by name
and appearance (`match-emblems`), and the `/organizations/emblems` review page. Owners are organizations and club groups;
an owner's primary emblem is its avatar. Current state: [../emblems.md](../emblems.md).

## Requires in the target
Image embeddings (`embed-images`, setfitcv CLIP), the local vision model (`llm` server, pyprompt), `entity_name_key`, group kinds
(`entity_group.kind = 'CLUB'`), the access registry (`tables/access.py`) and change triggers
(`tables/changes.py`). Embedded images ([embedded-images.md](embedded-images.md)) make it useful on documents.

## Data model
Migration `0122_emblem`: tables `emblem` (RLS by `dataset_ids`, FK `image.id` cascade, `entity.id` set null,
unique `(image_id, md5(bounding_box))`, one primary per owner) and `emblem_match` (ids only, unique
`(emblem_id, entity_id)`), touch triggers on both, and the built-in `emblem` content tag (icon `shield`).

## Files
- **schemas**: new `identity/emblem.py`; `ingestion/enrichment.py` (`EMBLEM_DETECTION`, `EMBLEM_MATCHING`,
  dependencies, `EMBLEM_MATCHING` runs after `ENTITY_EXTRACTION`); `ingestion/dataset_request.py`
  (`EmblemDetectionParams`, `EmblemMatchingParams`, commands); `ingestion/estimation.py` (order, image unit,
  note); `ingestion/run_plan.py` (dataset-wide steps).
- **datastores**: new `tables/emblem.py`, `tables/emblem_match.py` (registered in `tables/__init__.py`,
  `access.py` VISIBILITY / NOT_CONTENT, `changes.py` CHANGE_COLUMNS); new `repositories/emblem.py`;
  `_merge.py` moves emblems on merge; migration above.
- **orchestration**: new `emblems.py`; `cli.py` commands `find-emblems`, `match-emblems`; `pyproject.toml`
  extra `emblems = ["setfitcv"]`; pyprompt `emblem` pack (`prompts/emblem/v1.md`, `LlmEmblem` + `LlmEmblems`, `PromptRunner.find_emblems`); `uv.lock`; `tests/test_emblems.py`, datastores `tests/test_emblem_look_alikes.py`.
- **api**: new `routes/emblems.py`, registered in `main.py`; `routes/enrichments.py` (`_RUN_TRACKED`).
- **fix carried with it**: the frontend `EntityCreatePayload` sends `datasetIds` (a list, as `EntityCreate`
  requires); `entity-mention-popover.tsx` create and resolve-to-new-entity calls updated.
- **frontend**: `features/emblems/*`, the `/organizations/emblems` page (an **Emblems** button on Organizations, no nav entry), the emblems section and avatar
  on organization / club pages, the two steps in `features/datasets/request-types.ts` and
  `enrichment-steps.ts`.
- **docs**: `emblems.md`, `cli.md`, `running-analytics.md`, `glossary.md`, `README.md`, `proposals/emblems.md`.
- **root `pyproject.toml`**: `**/migrations/**` ignores TID253 (alembic at module level).

## Config, services, dependencies
`IMAGE_EMBEDDING_MODEL_DIR` (CLIP text tower for the prompts). No new services.

## Order
Migration, then `embed-images` → `find-emblems` → (`extract-entities`) → `match-emblems`; re-run
`match-emblems` after assigning emblems.

## Check it works
`find-emblems` prints counts (`images`, `candidates`, `emblems`, `not_emblem`); `/organizations/emblems` shows unidentified marks; assign
one, re-run `match-emblems`, and its look-alikes are assigned or proposed.
