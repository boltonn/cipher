# Identity documents: integration notes

**Partly built.** 2026-12-10: the MRZ reader (`analytics/pyiddoc`), the Gemma 4 reading pack
(pyprompt `identity_document`) and the benchmark script. 2026-12-11: the `identity_document` table,
`cipher read-identity-documents` and the `us_ssn` national-id selector. Later on 2026-12-11: documents
became structured records that `resolve-entities` matches (no person creation in the step), new
resolution steps (record attributes, agreeing date of birth / sex, birth-date twins, document links),
the `driving_licence` selector, country names to ICAO codes, MRZs in text parsed by pyiddoc, and the
review API + UI (Entities → Identity documents, person pages). Not built: barcodes (a separate feature),
an "also seen" view of conflicting attribute values. 2026-12-12: live MRZ checking and MRZ correction,
birth-date twins across dataset membership, `person.date_of_birth` as a date. Design:
[proposals/identity-documents.md](../proposals/identity-documents.md).

## What it adds
- A pure-Python MRZ reader. It covers every ICAO 9303 layout and the pre-2021 French ID card, keeps
  each check with its position, and repairs and records OCR misreads.
- A caption-based reader for the printed fields (`pyiddoc.read_printed`), with no model.
- A pyprompt task that reads an identity document's printed fields from an image with a local Gemma 4.
  It can be given the OCR text and the MRZ values whose checks passed.
- A benchmark that compares the two, and their combination, on DocXPand-25k.
- `identity_document` rows with each field's source (`mrz` / `llm` / `ocr` / `user`), every MRZ check and
  repair, the name forms and review flags; a pipeline step that fills them.
- Each document is a **structured record** (`mentioned_type` structured_field, `mentioned_id` the
  document id, `field_path` `identity_document`): one unresolved person name, attribute claims
  (`date_of_birth` ISO, `nationality` ICAO code, `sex`, `place_of_birth`) and the number as a selector
  (`passport` / `national_id` / `driving_licence`). `resolve-entities` matches or creates the person
  like any contact card; the safe rule (exact number + agreeing name) links the number.
- Resolution links step, in order: `record_attributes_attached` (a record's attribute mentions take the
  entity its name resolved to; any structured record, not only documents), `person_attributes_filled`
  (empty `person.date_of_birth` / `sex` filled only when every claim agrees; disagreement fills nothing),
  `birth_date_twins_merged` (auto-created people with the same full date of birth and agreeing names,
  like address twins; every person in the dataset's membership `dataset_ids` takes part, so a verified
  person found elsewhere is merged into; names agree by `same_person` against any of the keeper's names
  or with given names dropped in order; never a verified one merged away, never across a sex disagreement),
  `identity_documents_linked` (`identity_document.person_id`, the other name forms as aliases, the
  largest unassigned face as an AUTOMATIC portrait).
- pyselectors: `driving_licence` selector type (needs a licence cue word; separators dropped);
  passport MRZs in text are parsed by pyiddoc and only the checked document number becomes the
  selector (`attributes.source = mrz`); the `mrz` library dependency is gone.
- pyiddoc `country_code()`: codes, names in the target languages (Natural Earth, built into
  `data/country_names.json` by `scripts/build_country_names.py`) and nationality words → ICAO code.
- API `/identity-documents`: list (`datasetIds`, `personId`, `documentType`, `isRejected`, `page`,
  `limit`), get, `/{id}/image` (the image or PDF page as JPEG), `PUT /{id}` correction
  (`changed` = `DocumentFieldName` values; edited fields become `source: user`, the record is
  re-written), `POST/DELETE /{id}/reject`.
- Frontend `features/identity-documents/`: Entities tab "Identity documents" (list + dialog with the page
  beside every field; machine-read values amber, MRZ checks and repairs), and a section on person and
  entity pages.
- pyselectors: `national_id` subtype `us_ssn` (dashed form needs no cue word; spaced / bare need
  "SSN" / "social security" nearby; unissuable numbers rejected).

## Requires in the target
- pyprompt with the `_structured` helper. Gemma 4 E4B served by vLLM with image input
  (`--limit-mm-per-prompt '{"image": 1, "audio": 0}'`, `TRITON_ATTN` on Ampere).
- pyocr with the `indra` extra, for the benchmark only.

## Data model
`0085_identity_document.py`: table `identity_document`.
- Unique on (`dataset_id`, `sha256`, `page_number`); indexes on `sha256`, `document_number`, `person_id`.
- Fields as columns, plus JSONB `details`, `mrz_checks`, `mrz_repairs`, `fields`.
- Enum-valued columns (`document_type`, `mrz_format`, `sex`) are plain strings holding the values.
- Row-level security follows `dataset_id`, like mentions. The migration creates only this table's
  policies (`policy_sql`): re-running `access_sql()` locks `entity`, which a running pipeline may hold.
- A `cipher_touch` change trigger on `date_updated`.

`EnrichmentType.IDENTITY_DOCUMENT` (`identity_document`) is a non-native enum value: no migration. Keep
enum names to 23 characters or fewer, the `enrichment.enrichment_type` column width.

## Files
- **analytics/pyiddoc/** (new, copy whole): `schemas.py`, `layouts.py`, `mrz.py`, `countries.py`,
  `printed.py`, `tests/test_mrz.py`, `tests/test_printed.py`, `README.md`, `pyproject.toml`. Add `"analytics/pyiddoc"` to the root
  `[tool.uv.workspace] members`.
- **analytics/pyprompt:**
  - `prompts/identity_document/v1.md` (new).
  - `schemas.py`: `LlmIdentityDocument`. Every field is required and nullable, so guided decoding writes
    each one.
  - `prompts/registry.py`: `IDENTITY_DOCUMENT` task.
  - `settings.py`: `max_identity_document_tokens` (600).
  - `runner.py`:
    - `read_identity_document(image_url, *, ocr_text)`
    - `IMAGE_TOKENS = 1120`
    - `_structured` gains `image_url` and `extra_body`
    - `_messages` builds an image + text user message
  - `tests/test_templating.py`: the registry set includes the new task.
- **analytics/pyvllm/src/pyvllm/models.py**: the `llm` spec now serves Gemma 4 E4B (it was Qwen):
  `gemma4` tool and reasoning parsers, one image per request, 24k context, GPU 1.
- **api/src/cipher/api/agent/provider.py**: the local model option and `LOCAL_AGENT_SETTINGS`
  (Gemma's sampling: temperature 1.0, top_p 0.95, top_k 64, thinking on with a 1k cap).
- **scripts/benchmarks/eval_identity_documents.py** (new). Its checked-MRZ fields come from `MrzResult.checked_fields()`.
- **analytics/pyiddoc** (2026-12-11): `words.py` (`document_titles`, `looks_like_document`),
  `MrzResult.checked_fields()`, `PartialDate.iso()`; test in `tests/test_printed.py`.
- **analytics/pyselectors**: `packs/data/national_id.us.json` (new), `validate.py` `_v_national_id_us`,
  test in `tests/test_extract.py`.
- **Schemas**:
  - `graph/ontology.py`: `SelectorSubtype.US_SSN`.
  - new `identity/identity_document.py`.
  - `ingestion/enrichment.py`: `IDENTITY_DOCUMENT`, which depends on `OCR` and `IMAGE_EMBEDDING`.
  - `ingestion/estimation.py`: order, eligible groups and unit.
  - `ingestion/dataset_request.py`: `IdentityDocumentParams` and its command.
  - `ingestion/run_plan.py`: the step uses the LLM service.
- **Datastores**:
  - new `tables/identity_document.py`, registered in `tables/__init__.py`.
  - `tables/access.py`: the `identity_document` policy.
  - `tables/changes.py`: the change column.
  - new `repositories/identity_document.py`. `save` never overwrites a row an analyst corrected or
    rejected, and keeps `person_id` / `face_id`.
- **Pipelines**:
  - `pyproject.toml`: extra `identity-documents = ["pyiddoc", "pyocr[indra]", "setfitcv"]` and the
    pyiddoc source.
  - new `read_identity_documents.py`.
  - `cli.py`: the `read-identity-documents` command.
  - new `tests/test_read_identity_documents.py`.
- **Later 2026-12-11**:
  - new `pipelines/.../identity_document_records.py` (`DocumentRecorder`, `name_forms`, `claims`,
    `NUMBER_SELECTOR`; no OCR/model imports, so the API uses it) and `identity_document_links.py`;
    `resolution.py` `_links` gains the four steps.
  - schemas: `SelectorType.DRIVING_LICENCE` (PERSON may hold it; PERSON `mention_attributes` gains
    `sex`, `place_of_birth`), `DocumentFieldName`, `IdentityDocumentPublic`, `IdentityDocumentListParams`.
  - repository: `list_documents`, `get_public`, `correct`, `set_rejected`.
  - backend: `routes/identity_documents.py`, `deps/postgres.py` `IdentityDocumentDatastoreDep`,
    `main.py` router.
  - pyselectors: `packs/data/driving_licence.json`, `normalize.py` (`normalize_driving_licence`,
    `passport_number_from_mrz`), `validate.py` (`_v_driving_licence`; `_v_passport_mrz` removed),
    `packs/registry.py`, `pyproject.toml` (pyiddoc instead of `mrz`).
  - pyiddoc: `countries.py` `country_code`, `data/country_names.json`, `scripts/build_country_names.py`.
  - frontend: `features/identity-documents/` (new), `features/entities/types.ts` (`drivingLicence`,
    `usSsn`), selector icon maps (`entity-type-meta.tsx`, `node-glyphs.ts`, `selector-type-rows.tsx`),
    `app/(app)/entities/page.tsx` tab, `entities/[id]` and `persons/[id]` sections.
- **Docs**: `cli.md`, `running-analytics.md`, `glossary.md` (identity documents section), `ontology.md` (`us_ssn`).
- `.env`: `LLM__MODEL=google/gemma-4-E4B-it`.

- **2026-12-12**:
  - pyiddoc `mrz.py`: `field_check_digit(name, value)` (exported); line-count error reads as a sentence;
    test in `tests/test_mrz.py`.
  - new `pipelines/.../identity_document_checks.py`: `check_mrz(mrz, *, fields)`, `CHECKED_BY`,
    `mrz_values` (moved out of `read_identity_documents.py`, which imports them); pyiddoc only, so the API
    can use it. Tests `tests/test_identity_document_checks.py`.
  - schemas: `MrzCheckRequest`, `MrzCheckResult`; `IdentityDocumentCorrection.mrz`.
  - repository: `apply_mrz_check(document_id, checked, *, replace_mrz)`.
  - route: `POST /identity-documents/check-mrz`; `PUT /{id}` re-parses a sent MRZ (422 when unreadable)
    and re-checks every field after each save.
  - `identity_document_links.py`: `_TWINS` filters on `dataset_ids` (was `dataset_id`, which missed
    global/verified people), `_drops_given_names`, `_names_agree` (keeper aliases); tests
    `tests/test_birth_date_twins.py`.
  - `0086_person_birth_date.py`: `person.date_of_birth` `timestamptz` → `date` (UTC calendar date kept).
    Schemas `PersonBase` / `PersonUpdate` `date`; `resolve_entities._candidate_details` no `.date()`.
  - frontend: `identity-document-dialog.tsx` (editable `MrzPanel`, `FieldCheck`, Use MRZ values), `api.ts`
    `checkMrz`, hook `useMrzCheck`, `types.ts`; `components/date-picker.tsx` `isCalendarDate` (sends
    `yyyy-MM-dd`), used by the person dialogs and the DOB filters; `lib/utils.ts` `formatCalendarDate`
    for every DOB display.

## Config, services, dependencies
- pyiddoc depends only on pydantic.
- The pack sends `mm_processor_kwargs.max_soft_tokens=1120`, and only to a local provider.

## Order
1. Copy pyiddoc, add it to the workspace, and run `uv sync --inexact --package pyiddoc`.
2. Make the pyprompt changes, then run its tests.
3. Point pyvllm `llm` at Gemma 4, restart it with `pyvllm up llm`, and set `LLM__MODEL`.
4. Schemas, then the table and migration (`alembic upgrade head`), then the repository.
5. The pipeline extra (`uv lock`), `read_identity_documents.py`, the CLI. Run `ocr`, `embed-images` and
   `detect-faces` first, then `cipher read-identity-documents --dataset-name <d> --limit 8` and look at
   the rows before the full run.

## Check it works
- `uv run --no-sync pytest analytics/pyiddoc/tests analytics/pyprompt/tests`
- Every ground-truth MRZ in DocXPand-25k (13,441 zones, `RP_CARD_TD2` excluded) parses with all checks
  passing and no repairs.
- `scripts/benchmarks/eval_identity_documents.py --per-template 1 --out <dir>` runs end to end.
- `uv run --no-sync pytest pipelines/cipher-orchestration/tests/test_read_identity_documents.py analytics/pyselectors/tests`
- On a dataset with documents: `cipher read-identity-documents --dataset-name <d> --limit 8`, then read the
  `identity_document` rows. A passport with a clean MRZ has `is_mrz_valid` true, `fields.document_number.source`
  `mrz` and record mentions (`extractor = 'iddoc'`). Then `cipher resolve-entities`: its summary shows
  `record_attributes_attached`, `person_attributes_filled`, `birth_date_twins_merged`,
  `identity_documents_linked`; documents get `person_id`, the number a `has_selector` edge.
  `--rebuild` then gives the same rows.
- `GET /identity-documents?datasetIds=<d>` returns camelCase keys including `fields` (`givenNames`).
- `POST /identity-documents/check-mrz` with the ICAO TD3 specimen returns `isMrzValid: true`; change one
  date digit and that check fails with `digit` / `computed`.
- `uv run pytest pipelines/cipher-orchestration/tests/test_identity_document_checks.py tests/test_birth_date_twins.py`

## How a field is chosen
1. An MRZ value whose own check and the composite check pass wins. The model's different value is
   kept as `other_value`.
2. Exception: if a repair touched that value and the model read something else, the model wins. A
   one-character repair can land on another number that passes both checks (`L898902C4` was
   "repaired" to `LB98902C4`).
3. Otherwise the model's value, with the failed MRZ value shown as `is_valid: false`.
4. Then an unchecked MRZ value, then printed captions (`ocr`).
5. Codes and sex come from the MRZ only when every check passes.

## Gotchas
- A portrait links only if `detect-faces` ran on the image first; re-read with `--rescan` after it.
- `read-identity-documents` no longer creates people: run `resolve-entities` after it.
- Two documents with the same name but different dates of birth stay one person if the names resolved
  together; the person's date of birth is then left empty and both claims are visible. Correct the
  wrong document (often a model-read licence date) in the review dialog.
- Before 0086 a date of birth typed in the browser was stored at local midnight (`05:00 UTC`) and never
  equalled the same date read from a document, so merges raised `MergeConflictError` and twins stayed
  apart. Apply 0086 before relying on twin merges.
- A portrait that already belongs to someone else is not moved (logged; the document still links).
- Several files with the same image share one row (sha256 + page); each file gets its own mentions.
- Guided decoding with every field required: after `"is_identity_document": false`, Gemma pads with
  whitespace to the cap. pyprompt keeps that answer (`StructuredOutputError.partial`, `not_a_document`).
- `analytics/pyprompt`: `errors.py` (`StructuredOutputError.partial`), `runner.py`
  (`read_identity_document` keeps a cut-off "not a document"), `schemas.py` (`LlmIdentityDocument.not_a_document`).
- Gemma 4's default image budget is 280 tokens: card text is unreadable at that size. Set 1120 per
  request.
- Asked to copy an MRZ, Gemma 4 E4B loops on `<` until the token cap. The pack reads printed fields
  only; the MRZ comes from OCR plus pyiddoc.
- A non-strict schema whose fields have defaults lets Gemma stop after a few fields. Keep every field
  required.
- `ProcessPoolExecutor` (Indra) uses spawn, so scripts that use it must be files, not stdin.
