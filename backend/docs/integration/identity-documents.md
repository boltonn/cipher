# Identity documents: integration notes

Field boxes (the reader's, and an analyst's drawn or relabelled ones): [region-boxes.md](region-boxes.md).

**Partly built.** 2026-12-10: the MRZ reader (`analytics/pyiddoc`), the Gemma 4 reading pack
(pyprompt `identity_document`) and the benchmark script. 2026-12-11: the `identity_document` table,
`cipher read-identity-documents` and the `us_ssn` national-id selector. Later on 2026-12-11: documents
became structured records that `resolve-entities` matches (no person creation in the step), new
resolution steps (record attributes, agreeing date of birth / sex, birth-date twins, document links),
the `driving_licence` selector, country names to ICAO codes, MRZs in text parsed by pyiddoc, and the
review API + UI (Entities → Identity documents, person pages). Not wanted: barcodes. 2026-12-12: live MRZ checking and MRZ correction,
birth-date twins across dataset membership, `person.date_of_birth` as a date. Later on 2026-12-12: an
analyst's `identity_document` label queues the step and counts as a document; the file page lists the
documents on its content ([tag-vocabulary.md](tag-vocabulary.md)). Same day: the person page suggests people
with the same full date of birth and an agreeing name (see "Date-of-birth suggestion" below). Design:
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
- pyiddoc `country_code()`: ICAO's own codes (`D`, `XXA`, `UNK`…), then `cipher-places`'
  `Gazetteer.country()` (alpha-2/alpha-3 codes in any case, names in every indexed language, Natural
  Earth's alternate names, nationality words) → ICAO code. pyiddoc depends on `cipher-places`.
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
  - new `libs/cipher-orchestration/.../identity_document_records.py` (`DocumentRecorder`, `name_forms`, `claims`,
    `NUMBER_SELECTOR`; no OCR/model imports, so the API uses it) and `identity_document_links.py`;
    `resolution.py` `_links` gains the four steps.
  - schemas: `SelectorType.DRIVING_LICENCE` (PERSON may hold it; PERSON `mention_attributes` gains
    `sex`, `place_of_birth`), `DocumentFieldName`, `IdentityDocumentPublic`, `IdentityDocumentListParams`.
  - repository: `list_documents`, `get_public`, `correct`, `set_rejected`.
  - backend: `routes/identity_documents.py`, `deps/postgres.py` `IdentityDocumentRepositoryDep`,
    `main.py` router.
  - pyselectors: `packs/data/driving_licence.json`, `normalize.py` (`normalize_driving_licence`,
    `passport_number_from_mrz`), `validate.py` (`_v_driving_licence`; `_v_passport_mrz` removed),
    `packs/registry.py`, `pyproject.toml` (pyiddoc instead of `mrz`).
  - pyiddoc: `countries.py` `country_code` (ICAO codes, then `cipher-places` `Gazetteer.country`).
  - frontend: `features/identity-documents/` (new), `features/entities/types.ts` (`drivingLicence`,
    `usSsn`), selector icon maps (`entity-type-meta.tsx`, `node-glyphs.ts`, `selector-type-rows.tsx`),
    `app/(app)/entities/page.tsx` tab, `entities/[id]` and `persons/[id]` sections.
- **Docs**: `cli.md`, `running-analytics.md`, `glossary.md` (identity documents section), `ontology.md` (`us_ssn`).
- `.env`: `LLM__MODEL=google/gemma-4-E4B-it`.

- **2026-12-12**:
  - pyiddoc `mrz.py`: `field_check_digit(name, value)` (exported); line-count error reads as a sentence;
    test in `tests/test_mrz.py`.
  - new `libs/cipher-orchestration/.../identity_document_checks.py`: `check_mrz(mrz, *, fields)`, `CHECKED_BY`,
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
- `uv run --no-sync pytest libs/cipher-orchestration/tests/test_read_identity_documents.py analytics/pyselectors/tests`
- On a dataset with documents: `cipher read-identity-documents --dataset-name <d> --limit 8`, then read the
  `identity_document` rows. A passport with a clean MRZ has `is_mrz_valid` true, `fields.document_number.source`
  `mrz` and record mentions (`extractor = 'iddoc'`). Then `cipher resolve-entities`: its summary shows
  `record_attributes_attached`, `person_attributes_filled`, `birth_date_twins_merged`,
  `identity_documents_linked`; documents get `person_id`, the number a `has_selector` edge.
  `--rebuild` then gives the same rows.
- `GET /identity-documents?datasetIds=<d>` returns camelCase keys including `fields` (`givenNames`).
- `POST /identity-documents/check-mrz` with the ICAO TD3 specimen returns `isMrzValid: true`; change one
  date digit and that check fails with `digit` / `computed`.
- `uv run pytest libs/cipher-orchestration/tests/test_identity_document_checks.py tests/test_birth_date_twins.py`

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


## Date-of-birth suggestion (2026-12-12)
People birth-date twins won't merge on its own (verified or analyst-made) are suggested on the person page.
- **Migration** `0089_person_birth_date_index.py`: partial index `ix_person_date_of_birth` (also on `PersonTable`).
- **Schemas** `identity/person.py`: `MergeReason` (`same_date_of_birth`, `faces_look_alike`);
  `PersonMergeSuggestion.similarity_score` is now optional and gains `reasons`.
- **Pipelines** `identity_document_links.py`: `birth_date_matches(session, person_id)` (same full date, names
  agree either way by the twins rules, no sex conflict). Test: `tests/test_birth_date_twins.py` (rolled back).
- **Datastores** new `postgres/testing.py`: `rolled_back_session()` for tests on the dev Postgres.
- **API** `routes/persons.py` `GET /persons/{id}/merge-candidates`: date-of-birth matches first (with the face
  reason added when faces also match), then face matches.
- **Frontend** `features/persons/types.ts` (`MergeReason`, `MERGE_REASON_LABELS`), new
  `components/birth-date-match-notice.tsx` (on `app/(app)/persons/[id]/page.tsx` under the merge panel),
  `merge-person-dialog.tsx` (`initialSourceId`; chips show reasons, score only when faces matched).
- **Check:** two verified people "Thomas Gregory Wexley" / "Thomas G Wexley" born the same day show each other
  in the notice; Review merge opens the dialog with the other preselected.

## Attribute values from the data, "also seen" (2026-12-12)
Every value the files give a person's date of birth, sex, nationality and place of birth, with the files;
two values of a one-value attribute are flagged. Design: knowledge-model.md §2.
- **Schemas** `graph/ontology.py`: `TypeSpec.one_value_attributes` (person: date_of_birth, sex, place_of_birth).
  `graph/entity.py`: `AttributeFile`, `AttributeValue`, `EntityAttributeValues`.
- **Datastores** `repositories/entity.py`: `attribute_values(entity_id)` (mentions with an `entity_attribute`
  other than name, grouped by `normalized_value`, most files first; `chosen` from `person` date_of_birth / sex).
  `tables/file.py`, `tables/extracted_text.py`: `datetime.utcnow` defaults → `datetime.now(UTC)`.
  Test: `tests/test_entity_attributes.py` (rolled back).
- **API** `routes/entities.py`: `GET /entities/{entity_id}/attributes`.
- **Frontend** `features/entities/`: types `AttributeValue`, `EntityAttributeValues`; `api.ts`
  `getEntityAttributes`; new `hooks/use-entity-attributes.ts`, new `components/entity-attribute-values.tsx`
  (dates with the month spelled out, so a day/month swap is visible). `app/(app)/persons/[id]/page.tsx` renders
  it after Identity documents; *Use this value* calls the person update for date of birth / sex.
- **Check:** a person with two date-of-birth claims shows "2 values"; the file list opens; *Use this value*
  moves the check mark.

## Place of birth in resolution (2026-12-13)
- `resolve_entities.py`: `_RECORD_ATTRIBUTES` gains `place_of_birth`. `entity_resolution.py`
  `_f_attribute_agreement`: an agreeing place of birth is MODERATE (like nationality); a different one is no
  evidence either way. Match details read "place of birth X". Test in `tests/test_entity_resolution.py`.

## Portraits face detection missed (2026-12-13)
- `analytics/face/src/face/model.py`: `InsightFaceModel.infer(..., det_size=)` (detector input side for one call, via
  `det_model.detect(input_size=)`) and `find_portrait(img)`: tries `PORTRAIT_ATTEMPTS` (as given, turned 90/270/180,
  then 1280 px) and maps boxes and landmarks back with `face/utils/detection.py` `unrotate` / `unrotate_point`.
- `read_identity_documents.py` `find_missing_portraits`: page-1 image documents whose image has no unrejected face
  get the faces `find_portrait` finds (same `insightface-buffalo_l` model, so they match everyone else's).
  `cli.py read-identity-documents` runs it after reading: new `--face-model-dir` / `--face-model-device`
  (`FACE_MODEL_DIR`, required) and stage extras `identity-documents` + `face-detection`.
- `api/routes/faces.py` thumbnail: `face/utils/align.py` `upright_turn` levels the eyes with a quarter turn, so a
  face on a card photographed sideways shows upright (all face grids).
- On rag: 3 of 3 document photos with no face had one; PDF pages still get none (face detection skips PDFs).
- Tests: `analytics/face/tests/test_detection_unrotate.py`, `test_upright_turn.py`.

## Documents that disagree (2026-12-13)
- Schema `identity_document.py`: `CONFLICT_FIELDS` (date_of_birth, sex, place_of_birth: the ontology's one-value
  attributes, so the card agrees with "From the data" on the person page) and `DocumentConflict` (person, `fields`, `documents`, `portrait_similarity` =
  lowest cosine between two of the documents' portraits, `is_same_face` against `DEFAULT_FACE_SIMILARITY`).
- Repository `PostgresIdentityDocumentRepository.conflicts(dataset_ids, person_id)`; `list_documents` now shares
  `_public` with it. Specimens and rejected documents don't count; same-face people first.
- `GET /identity-documents/conflicts?datasetIds&personId` (declared before `/{id}`).
- Frontend: `document-conflict-card.tsx` (portrait per document, the disagreeing values, model verdict in the
  annotation colour; click opens the document dialog), a "Disagreeing" view with a count in
  `identity-documents-queue.tsx`, the card in `person-identity-documents.tsx`; corrections also refresh
  `["entities", "attributes"]`. Correcting the wrong document is the fix: the person drops off the list.
- Prompt `identity_document/v1.md`: numeric dates follow the issuing country's order (US month first). The rag
  conflict was a US licence's 09/03/1961 read day-first.
- Test: `libs/cipher-datastores/tests/test_document_conflicts.py`.

## Day and month order (2026-12-13)
- `pyiddoc/printed.py`: `MONTH_FIRST_COUNTRIES` (USA, FSM, MHL, PLW, PHL), `parse_date(text, month_first=)` and
  `printed_order(value, text=, month_first=)`: a model's ISO date whose digits match a numeric date in the page's
  OCR text in either order is re-read in the issuing country's order. `read_identity_documents.merge_fields`
  applies it to the model's dates and re-parses printed caption dates with the same order (`_is_month_first`:
  MRZ country, else the model's, else the printed one).
- `identity_document_links.swap_transposed_birth_dates`: when the OCR missed the date (it did on the rag licence),
  a model-read date of birth that is the same person's checked MRZ date with day and month swapped takes the MRZ
  order, unless the two portraits are different faces. The reading stays in `fields.date_of_birth.other_value`;
  the record mention's value moves too, then `fill_person_attributes` reruns. Runs in `resolve-entities`' links
  step as `birth_dates_swapped`, after `identity_documents_linked`.
- Conflict card: unchecked documents whose date is another's with day and month swapped get a **Swap day and
  month** button (a normal correction).
- Tests: `pyiddoc/tests/test_printed.py::test_numeric_dates_follow_the_issuing_countrys_order`,
  `libs/cipher-orchestration/tests/test_swapped_birth_dates.py`.

## Person place of birth + nationalities, settled conflicts (2026-12-13)
- Migration `0094_person_birth_place`: `person.place_of_birth` (string, as a document states it) and
  `person.nationalities` (string array, ISO alpha-3, not null, default `{}`; a person may hold two).
- Schemas: `PersonBase` / `PersonUpdate` gain `place_of_birth`, `nationalities` (explicit null clears; null
  nationalities store `[]`); `merge_choices` takes `place_of_birth`; `EntityAttributeValues.chosen` is now
  `list[str]` (stored value(s), incl. nationalities) and `is_conflicting` is false once a value is stored.
- Merge (`_merge.py`): `place_of_birth` joins `PERSON_MERGE_FIELDS` (409 choice on two values); nationalities are
  unioned. Frontend `merge-conflict-choices.tsx` labels `placeOfBirth`.
- `fill_person_attributes` also fills an empty place of birth when every claim agrees, and empty nationalities
  with every claimed code.
- `IdentityDocumentRepository.conflicts`: a field counts only while the person has no stored value for it
  (`LEFT JOIN person`, `bool_and(p.<field> IS NULL)`): the analyst's choice settles it without editing a document.
- Frontend: person page header shows place of birth / nationalities; "From the data" offers **Use this value**
  for place of birth and **Add / Remove** for nationality, and shows a settled one-value attribute as "Settled";
  edit-person dialog has both fields. Conflict card: when a clear majority (> half, at least two) of documents
  agree and no outvoted document is MRZ-checked, **Use <value> as the <field> (n of m documents)** stores it on
  the person; a misread document is still corrected by opening it.
- Tests: `test_document_conflicts.py` (place of birth conflict, settled by a stored value),
  `test_entity_attributes.py` (stored value settles).

## Upright document images (2026-12-13)
- `GET /identity-documents/{id}/image` turns the image by its portrait's eye line (`face/utils/align.py`
  `landmarks_turn`, shared with the face thumbnail route). The document dialog also has rotate-left/right
  buttons (view only, nothing stored).
