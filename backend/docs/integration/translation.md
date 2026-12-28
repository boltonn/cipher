# Translation: integration notes

Text-region labels and the shared box layer: [region-boxes.md](region-boxes.md).

**Built** 2026-11-30 to 2026-12-06. How it works: [translation.md](../translation.md). Still to
build: [proposals/translation.md](../proposals/translation.md).

## What it adds

Non-English text shown in English: search hits, the file viewer (Preview / Text × Original / English), rendered HTML emails,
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
| `extracted_text.layout` (JSONB list of `PageBlock`: page, label, text, normalized box, lines, offsets; `JSONB(none_as_null=True)` so "no blocks" is SQL NULL) | `0081_extracted_text_layout.py` |
| `chunk.text_translated` (text), `chunk.translation_ids` (varchar[], GIN `ix_chunk_translation_ids`); drops `ix_chunk_text_bm25` so the API rebuilds it with `text_translated` | `0082_chunk_text_translated.py` |

All are plain additions. In this repo 0076 revises 0075 (relationship evidence) only because of
build order; there's no dependency between them.

## Files

**Schemas** (`libs/cipher-schemas/src/cipher/schemas/`)
- new `content/translation.py`: Translation, ChunkTranslation, FileTranslation, review and request models.
- new `content/layout.py`: layout blocks shared with pyparse (`<sN>` formatting tags).
- `content/search.py`: chunk `language`; search param `languages` (filter).
- `ingestion/dataset_request.py`, `ingestion/enrichment.py`, `ingestion/estimation.py`,
  `ingestion/run_plan.py`: `detect-language` and `translate` as enrichment steps / request params.
- `interaction/llm.py`: `LOCAL_TRANSLATE_BASE_URL` (:8012) and `LOCAL_TRANSLATE_MODEL` defaults.

**Datastores** (`libs/cipher-datastores/src/cipher/datastores/`)
- new `postgres/tables/translation.py`, `postgres/repositories/translation.py`
  (`PostgresTranslationRepository`: lookup by hash, upsert never overwriting `is_corrected`, review list, correction);
  register both in the packages' `__init__.py`.
- `postgres/repositories/chunk_retrieval.py` + `elasticsearch/repositories/chunk_retrieval.py`,
  `elasticsearch/repositories/text_chunk.py`, `base/retrieval.py`: `languages` filter, `language_facets()`.

**Analytics**
- `pyprompt`: new `prompts/translate/` pack, new `translation.py` (placeholders, checks, issues),
  `runner.py` (`PromptRunner.translate`), `settings.py` + `prompts/registry.py`
  (`PACK_LLMS__<HANDLE>__*`: a pack names its own model). Test: `tests/test_translation.py`.
- `pyvllm`: `models.py` + `cli.py`, a `translate` spec (Gemma 4 E4B, :8012, GPU 0).
- `pyselectors`: new `protect.py` (`protected_spans`: selectors, URLs, hashes, letter-digit codes),
  exported from `__init__.py`. Test: `tests/test_protect.py`.
- `pyparse`: new `layout/` package (docx, pptx/xlsx shared strings, html, pdf blocks; read and
  rewrite in place; PDF lines in right-to-left scripts put in reading order with `python-bidi`) + the
  `layout` extra in `pyproject.toml`. Tests: `tests/test_layout_*.py`.
- `pyocr`: `pages.py` `unreadable_pages` (PDF pages whose RTL text is stored backwards, whose lam-alef
  ligatures read alef-lam (`swapped_lam_alef`), or whose text layer is glyph codes (`is_garbled`), go to
  OCR),
  `indra.py`. Tests: `tests/test_pages.py`, `tests/fixtures/`.

**Orchestration** (`libs/cipher-orchestration/src/cipher/orchestration/`)
- new `language.py` (fastText lid.176 per chunk, lingua optional: `LanguageDetector`), `detect_language.py`, `translate.py`
  (`translate_chunks`, `file_segments`, `translated_document`, `translate_workflow`).
- `cli.py`: `cipher detect-language`, `cipher translate` (`--all-pages`: `translate_file_pages` per file).
  `translate.py`: `translated_document(pages=)`, `page_at_offset`; pyparse `read_pdf(pages=)`,
  `write_pdf_overlay(pages=)`, `pdf_page_texts`, `pdf_page_count` (pypdfium2 in the `layout` extra). `ocr.py`: uses `unreadable_pages`.
- `pyproject.toml`: extras `language-detection`, `translation`.
- Tests: `tests/test_translate_segments.py`, `tests/test_ocr_layout.py` (numbered label English, block moves), `tests/test_language.py`.

**API** (`api/src/cipher/api/`)
- new `routes/translations.py`: `POST /chunks/translate`, `GET|POST /files/{id}/translation`,
  `POST /files/{id}/translation/email`, `GET /files/{id}/translation/download` (`page=N`: one PDF page),
  `GET /files/{id}/translation/page` (`FilePage`: the page a hit is on),
  `GET /datasets/{id}/translations/review`,
  `PUT /translations/{id}`.
- `routes/files.py`: `GET /files/{id}/text` returns `layout`; admin block edits on every copy of the text:
  `PUT /files/{id}/text/blocks/{index}` `{box}` moves / resizes one (`correct_text.correct_block_box`,
  `PageBlockBoxRequest`); `DELETE /files/{id}/text/blocks/{index}?dryRun&rerun` removes one with its text
  (`remove_block`); `POST /files/{id}/text/blocks` `{page, box, text, dryRun, rerun}` adds a drawn one
  (`add_block`, `PageBlockCreate`). Remove/add go through `correct_text(..., layout=)` and return a
  `TextCorrectionSummary`; every block edit sets `is_content_corrected` (OCR re-runs skip the text). A correction that empties
  the text (`has_text`) deletes its chunks and labels the copies' content `has_text` negative as the
  analyst (positive when it fills an empty one).
- `main.py`: `app.include_router(translations.router, dependencies=SCOPED)`.
- `deps/postgres.py`: `TranslationRepositoryDep`.
- `routes/search.py`: `GET /search/language-facets`; `languages` passed through.
- `pyproject.toml`: pyprompt / pyparse layout deps.

**Frontend** (`frontend/`)
- new `features/translation/` (api, types, hooks, components: machine-translation label,
  translated email, translated file text, translation editor, review
  dialog, review link), new `lib/languages.ts`.
- new `features/search/components/language-filter.tsx`, `features/search/hooks/use-language-facets.ts`.
- changed: `features/search/` (`results-list`, `file-result-group`: Original / English switch;
  `preview-pane`: Preview / Text and Original / English switches (`translated-file-preview`: a PDF a page
  at a time from the hit's page via `useTranslatedFilePage`, next page prefetched); `search-toolbar`, `search-filters-bar`, `search-scope-summary`,
  `use-search-controller`, `types.ts`, `api.ts`: language filter),
  `app/(app)/search/text/page.tsx`, `features/datasets/components/enrichment-pipeline.tsx`
  ("N to review" link), `features/datasets/request-types.ts`.
- OCR block edits: `features/files/components/page-blocks.tsx` (box + text saved together from one dialog, Not text, `DrawSurface` +
  `NewPageBlockDialog`; `PageBlocksLayer` takes `page` and an optional `drawing`; `useTextRegions(fileId)`
  = the Text regions / Draw box toggles, overlay and dialogs, used by `file-workspace.tsx` (file page and
  every `FileViewerDialog`) and `preview-pane.tsx`), `file-text-correction.tsx` (`CorrectionReviewDialog`,
  shared by text edits and block add/remove: no step checkboxes, saving sends the dry run's `rerunnable` as
  `rerun`), `features/files/api.ts` (`useAddTextBlock`, `useRemoveTextBlock`; saves refresh `["search"]`),
  `types.ts` (`PageBlockCreate`, `PageBlockRemove`), `file-viewer-content.tsx` (passes the page number).
- `orchestration/restage.py`: `RESTAGERS` also re-queues `LANGUAGE_DETECTION` and `TRANSLATION` after a
  correction.

**Docs**: `docs/translation.md`, `docs/cli.md`, `docs/running-analytics.md`, `docs/glossary.md`,
`docs/viewers.md`.

## Config, services, dependencies

- `pyvllm up translate` (port 8012, GPU 0; shares the GPU with the `ocr` model, so they take turns).
- `PACK_LLMS__TRANSLATE__*` (provider, model, key, base URL) for the pack; the API never loads a model. A
  non-`local` provider (any OpenAI-compatible API) skips starting pyvllm and vLLM-only request options.
- `fasttext-wheel` (CPU) + the lid.176 model at `LANGUAGE_MODEL_PATH` (default `$MODEL_DIR/fasttext/lid.176.bin`,
  from https://dl.fbaipublicfiles.com/fasttext/supervised-models/lid.176.bin, CC BY-SA 3.0); `LANGUAGE_DETECTOR=lingua`
  plus the `language-detection-lingua` extra for lingua instead; `pyparse[layout]` (now with Pillow, for images).
- `TRANSLATION_CACHE_URI` (backend): folder or `s3://` prefix for built translated files.
- Elasticsearch chunk read model: new `text_translated` field; run `cipher sync-search --index chunks --rebuild`
  once, then `cipher translate` (or re-translate) so chunks get their English.
- `cipher ocr` defaults to `--engine indra` (CPU; records `extracted_text.layout`); request form default
  changed to match. Indra weights once: `cipher download-models --only indra-ocr`.

## Order

1. Analytics: `pyselectors.protect`, `pyparse.layout`, `pyprompt` translate pack, `pyvllm` spec. Run their tests.
2. Schemas + migrations + `translation` table/repository.
3. `language.py` + `cipher detect-language`; run it on a dataset (fills `chunk.language`).
4. `translate.py` + `cipher translate`.
5. API routes, then search changes (`languages`, language facets).
6. Frontend: `features/translation`, then the search and viewer hooks into it.

## Check it works

- `cipher detect-language --dataset <name>` then `SELECT language, count(*) FROM chunk GROUP BY 1`.
- With the server up, `POST /chunks/translate` on a Russian chunk returns `textTranslated`; a second
  call is served from the `translation` table (no model call).
- Viewer Preview + English on a .docx, an OCR'd PDF and a diagram image; the download opens in Word with formatting kept.
- `extracted_text.layout` filled after `cipher ocr` (Indra); a second open of a translated file comes from `TRANSLATION_CACHE_URI`.
- A failing check shows in "N to review" on the dataset page; correcting it updates every file with that passage.

## Gotchas

- The cache key is the **normalized** text; change normalization and every row misses.
- Re-runs must never overwrite `is_corrected` rows.
- Without the `translate` server the API returns 503 naming the command (for a hosted API: the endpoint, or
  that the key was refused); don't load a model in the API.
- Machine translation is AI output: amber (annotation colour) with the "Machine translation from …" label.
