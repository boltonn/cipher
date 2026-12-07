# Translation: integration notes

**Built** 2026-11-30 to 2026-12-06. How it works: [translation.md](../translation.md). Still to
build: [proposals/translation.md](../proposals/translation.md).

## What it adds

Non-English text shown in English: search hits, the file viewer's English tab, rendered HTML emails,
and downloads of Word / PowerPoint / Excel / PDF files translated in place. Every distinct passage is
translated once and cached in a `translation` table, analysts correct translations that failed a
check, and search can match a query's translations as keywords.

## Requires in the target

- `chunk` table with `text` and a `language` column (`chunk.language` exists since migration
  0019_chunk_table; add it if the target lacks it).
- `extracted_text`, file access through row-level security (`SCOPED` router dependency,
  `access.scope(dataset_ids)`), `CurrentUserDep`.
- `analytics/pyprompt` (prompt packs + `PromptRunner`), `analytics/pyvllm` (model specs),
  `analytics/pyselectors`, `analytics/pyparse`, `analytics/pyocr`.
- A GPU with room for Gemma 4 E4B (most of a 24 GB card).

## Data model

| Change | Migration |
|---|---|
| New table `translation`: `id` = `sha256("en:" + normalized text)`, `source_language`, `target_language`, `text_translated`, `text_machine`, `model`, `issues` (JSONB), `is_corrected`, `corrected_by`, `date_created`, `date_corrected` | `0074_translation.py` |
| `translation.text_source`, `translation.dataset_ids` (text[]) + GIN index `ix_translation_dataset_ids` | `0076_translation_review.py` |

Both are plain additions. In this repo 0076 revises 0075 (relationship evidence) only because of
build order; there's no dependency between them.

## Files

**Schemas** (`libs/cipher-schemas/src/cipher/schemas/`)
- new `content/translation.py`: Translation, ChunkTranslation, FileTranslation, review and request models.
- new `content/layout.py`: layout blocks shared with pyparse (`<sN>` formatting tags).
- `content/search.py`: chunk `language`; search params `languages` (filter) and `query_variants`
  (extra keyword forms).
- `ingestion/dataset_request.py`, `ingestion/enrichment.py`, `ingestion/estimation.py`,
  `ingestion/run_plan.py`: `detect-language` and `translate` as enrichment steps / request params.
- `interaction/llm.py`: `LOCAL_TRANSLATE_BASE_URL` (:8012) and `LOCAL_TRANSLATE_MODEL` defaults.

**Datastores** (`libs/cipher-datastores/src/cipher/datastores/`)
- new `postgres/tables/translation.py`, `postgres/repositories/translation.py`
  (`PostgresTranslationRepository`: lookup by hash, upsert never overwriting `is_corrected`, review list, correction);
  register both in the packages' `__init__.py`.
- `postgres/repositories/chunk_retrieval.py` + `elasticsearch/repositories/chunk_retrieval.py`,
  `elasticsearch/repositories/text_chunk.py`, `base/retrieval.py`: `languages` filter,
  `query_variants` (a keyword match on any variant counts), `language_facets()`.

**Analytics**
- `pyprompt`: new `prompts/translate/` pack, new `translation.py` (placeholders, checks, issues),
  `runner.py` (`PromptRunner.translate`), `settings.py` + `prompts/registry.py`
  (`PACK_LLMS__<HANDLE>__*`: a pack names its own model). Test: `tests/test_translation.py`.
- `pyvllm`: `models.py` + `cli.py`, a `translate` spec (Gemma 4 E4B, :8012, GPU 0).
- `pyselectors`: new `protect.py` (`protected_spans`: selectors, URLs, hashes, letter-digit codes),
  exported from `__init__.py`. Test: `tests/test_protect.py`.
- `pyparse`: new `layout/` package (docx, pptx/xlsx shared strings, html, pdf blocks; read and
  rewrite in place) + the `layout` extra in `pyproject.toml`. Tests: `tests/test_layout_*.py`.
- `pyocr`: `pages.py` `unreadable_pages` (PDF pages whose RTL text is stored backwards go to OCR),
  `indra.py`. Tests: `tests/test_pages.py`, `tests/fixtures/`.

**Pipelines** (`pipelines/cipher-orchestration/src/cipher/orchestration/`)
- new `language.py` (lingua per chunk), `detect_language.py`, `translate.py`
  (`translate_chunks`, `file_segments`, `translated_document`, `translate_workflow`).
- `cli.py`: `cipher detect-language`, `cipher translate`. `ocr.py`: uses `unreadable_pages`.
- `pyproject.toml`: extras `language-detection`, `translation`.
- Test: `tests/test_translate_segments.py`.

**API** (`backend/src/cipher/api/`)
- new `routes/translations.py`: `POST /chunks/translate`, `GET|POST /files/{id}/translation`,
  `POST /files/{id}/translation/email`, `GET /files/{id}/translation/download`,
  `POST /search/query-translations`, `GET /datasets/{id}/translations/review`,
  `PUT /translations/{id}`.
- `main.py`: `app.include_router(translations.router, dependencies=SCOPED)`.
- `deps/postgres.py`: `TranslationDatastoreDep`.
- `routes/search.py`: `GET /search/language-facets`; `languages` and `query_variants` passed through.
- `pyproject.toml`: pyprompt / pyparse layout deps.

**Frontend** (`frontend/`)
- new `features/translation/` (api, types, hooks, components: machine-translation label,
  query-translations row, translated email, translated file text, translation editor, review
  dialog, review link), new `lib/languages.ts`.
- new `features/search/components/language-filter.tsx`, `features/search/hooks/use-language-facets.ts`.
- changed: `features/search/` (`results-list`, `file-result-group`: Original / English switch;
  `preview-pane`: English tab; `search-toolbar`, `search-filters-bar`, `search-scope-summary`,
  `use-search-controller`, `types.ts`, `api.ts`: language filter + "All languages" query variants),
  `app/(app)/search/text/page.tsx`, `features/datasets/components/enrichment-pipeline.tsx`
  ("N to review" link), `features/datasets/request-types.ts`.

**Docs**: `docs/translation.md`, `docs/cli.md`, `docs/running-analytics.md`, `docs/glossary.md`,
`docs/viewers.md`.

## Config, services, dependencies

- `pyvllm up translate` (port 8012, GPU 0; shares the GPU with the `ocr` model, so they take turns).
- `PACK_LLMS__TRANSLATE__*` (base URL, model, key) for the pack; the API never loads a model.
- `lingua-language-detector` (CPU); `pyparse[layout]`.

## Order

1. Analytics: `pyselectors.protect`, `pyparse.layout`, `pyprompt` translate pack, `pyvllm` spec. Run their tests.
2. Schemas + migrations + `translation` table/repository.
3. `language.py` + `cipher detect-language`; run it on a dataset (fills `chunk.language`).
4. `translate.py` + `cipher translate`.
5. API routes, then search changes (`languages`, `query_variants`, language facets).
6. Frontend: `features/translation`, then the search and viewer hooks into it.

## Check it works

- `cipher detect-language --dataset <name>` then `SELECT language, count(*) FROM chunk GROUP BY 1`.
- With the server up, `POST /chunks/translate` on a Russian chunk returns `textTranslated`; a second
  call is served from the `translation` table (no model call).
- Viewer English tab on a .docx; the download opens in Word with formatting kept.
- A failing check shows in "N to review" on the dataset page; correcting it updates every file with that passage.

## Gotchas

- The cache key is the **normalized** text; change normalization and every row misses.
- Re-runs must never overwrite `is_corrected` rows.
- Without the `translate` server the API returns 503 naming the command; don't load a model in the API.
- Machine translation is AI output: amber (annotation colour) with the "Machine translation from …" label.
