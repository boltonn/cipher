# Embedded images: integration notes

**Built** 2026-12-20. How it works: [cli.md](../cli.md) (`extract-images`), [glossary.md](../glossary.md)
(**embedded image**), [pipeline.md](../pipeline.md) §2. First step of [proposals/emblems.md](../proposals/emblems.md).

## What it adds
The images inside PDF, Office (docx, dotx, pptx, xlsx, xlsb, and legacy doc, ppt, xls) and OpenDocument
files become child files of the document, like an email's inline images, so image search, faces, plates,
OCR and identity documents read them. A new pipeline step, `image_extraction` (`cipher extract-images`).

## Requires in the target
Email inline images as child files (`file.parent_id`, `file.is_attachment`), the output store
(`cipher.utils.output.OutputStore`), `PostgresFileRepository.bulk_upsert_files`, per-stage uv extras
(`ensure_stage_env`), the request wizard (`features/datasets/request-types.ts`).

## Data model
None. `image_extraction` fits the existing `enrichment.enrichment_type` column (VARCHAR 23, non-native
enum): a longer name would need the column widened. Children are ordinary `file` rows.

## Files
- **analytics/pyparse**: new `src/pyparse/parsers/document/{__init__,images}.py` (`iter_embedded_images`,
  `EmbeddedImage`, `MissingToolError`, `SUPPORTED_FILETYPES`); new extra `document = ["olefile", "pillow",
  "pypdfium2"]` (added to `all`); README section "Document images"; `tests/test_document_images.py`.
- **schemas** `ingestion/enrichment.py`: `EnrichmentType.IMAGE_EXTRACTION`; dependency
  `IMAGE_EXTRACTION: (TEXT_EXTRACTION,)`; new `ENRICHMENT_RUNS_AFTER` (image embedding, face and plate
  detection wait for image extraction only when both are planned; `run_plan.step_dependencies` reads it,
  `GET /enrichments/config` returns it as `runsAfter`); new `FILE_PRODUCERS` (archive + image extraction)
  subtracted in `affected_by_text_change`, so a text correction doesn't redo image steps.
  `ingestion/dataset_request.py`: `ImageExtractionParams` (`output_uri`), entries in
  `ANALYTIC_PARAM_MODELS` and `ANALYTIC_COMMANDS` (`extract-images`). `ingestion/estimation.py`: in
  `ESTIMATE_ORDER` after text extraction, in `CANDIDATE_STEPS`, eligible groups `("document", "table")`.
  `tests/test_text_correction.py`: image extraction asserted unaffected.
- **orchestration**: new `extract_images.py` (queue by filetype, claim loop, copies of a document already
  read are skipped, children stored and upserted by `(dataset_id, path)`); `cli.py` command
  `extract-images` (exit 1 when a document needed LibreOffice); `pyproject.toml` extra
  `image-extraction = ["pyparse[document]"]`, added to `cli`; `uv.lock`.
- **frontend**: `features/datasets/request-types.ts` (`imageExtraction` in `ENRICHMENT_TYPES`, its step
  depending on `textExtraction`, `paramSchemas.imageExtraction = noParams`);
  `features/datasets/enrichment-steps.ts` (label "Images in documents", `Images` icon);
  `features/docs/lib/analytics.ts` (pyparse entry); `enrichment-pipeline.tsx` tooltip lists run-after steps
  ("if selected"); `EnrichmentConfig.runsAfter`.
- **found in**: `FoundIn.IN_DOCUMENT` and `FoundIn.EMAIL_INLINE` (`content/search.py`, so every file is
  found some way), text search condition in
  `chunk_retrieval.structure_conditions`, image search `found_in` on `BaseImageSearchParameters` +
  `_found_in_condition` in `postgres/repositories/image.py`; frontend `FOUND_IN_OPTIONS`
  (`features/search/types.ts`) shared by the search filter bar and the image filter panel.
- **docs**: `cli.md`, `running-analytics.md` (step 3, diagram, copy-paste), `pipeline.md`, `glossary.md`,
  `search.md`.

## Config, services, dependencies
`olefile`, `pypdfium2`, `pillow` (pyparse `document` extra). LibreOffice (`soffice` on PATH, package
`libreoffice-draw`) only for vector-only EMF / WMF; without it those documents fail with
`missing: ...` and `retry-failed image_extraction` re-queues them once it is installed.

## Order
1. pyparse module, extra and tests (`pytest analytics/pyparse/tests/test_document_images.py`).
2. Schema registration (enrichment type, dependencies, `FILE_PRODUCERS`, params, commands, estimation).
3. `extract_images.py`, the CLI command, the orchestration extra; `uv lock`.
4. Frontend registration; `tsc --noEmit`.
5. Run on an existing dataset: `cipher extract-images --dataset-name <name>`, then the image steps.

## Check it works
- `cipher extract-images --dataset-name <name>` prints counts (`documents`, `images`, `copies`); a re-run
  queues nothing new.
- `select count(*) from file f join file p on p.id = f.parent_id where p.filetype_group = 'document' and
  f.filetype_group = 'image'` matches `images`.
- A document's page lists its images as files found in it; after `embed-images` they show on `/images`.

## Gotchas
- An existing dataset gets its images only from `extract-images`, then from re-running the image steps
  (they queue the new image files on their next run).
- A copy of a document already read in the dataset is skipped: its images hang off the first copy.
- Don't make `image_extraction` read text or be listed as a text reader: it waits for
  `text_extraction` only for the files that step creates (`FILE_PRODUCERS`).
