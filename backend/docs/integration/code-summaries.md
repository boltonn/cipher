# Summaries of any file, and zip-based filetypes: integration notes

**Built** 2026-12-18. How it works: [pipeline.md §2](../pipeline.md), the `content key` and
`archive extraction` entries in [glossary.md](../glossary.md).

## What it adds
Code files and images can be summarized, from the viewer's Summarize button and from `cipher summarize`
(which now includes `code` by default). Nothing but the summary is stored: a code file's source is read
when summarizing, and an image is sent to the vision model (resized, with any OCR text). A file without
text keeps its summary on its bytes (`chunk.sha256`), so search, filters, browse and chat find it; search
groups by the **content key** `coalesce(text_id, sha256)`. In chat, a summary hit cites the file (an image
as an image), not a passage. When OCR later gives a summarized image a text, its summary moves onto the text.
Separately, zip-based formats (whl, jar, apk, epub, odt/ods/odp, xpi, nupkg, msix) keep their own filetype
instead of being typed `zip` and unpacked. The viewer stops asking for the text of files that have none.

## Requires in the target
- File summaries (`orchestration/summarize.py`, summary chunks, `GET/POST /files/{id}/summary`).
- Shared content (`chunk.dataset_ids`, `cipher_content_datasets`, `shown_copies` / `exact_copy_texts`).
- pyprompt's `summarize` pack and `_structured(image_url=...)` (as the identity document reader uses).
- filetyper's `MagicNumberFilterTyper` with the OOXML zip check.

## Data model
`0115_byte_summaries`: `chunk.sha256` (nullable), `chunk.text_id` nullable, partial index `ix_chunk_sha256`,
checks `ck_chunk_text_or_bytes` (exactly one set) and `ck_chunk_bytes_only_summary`. Re-runs
`TRIGGER_FUNCTIONS`: `cipher_content_datasets` now keeps byte-keyed chunks' `dataset_ids` and copy fields
(from the copies without text). Its downgrade deletes byte-keyed chunks; re-apply the previous revision's
functions by hand if you downgrade.

## Files
- **schemas** `content/search.py`: `content_key()`; `TextChunk.text_id` optional, `sha256`, `content_key`
  property, validator (exactly one), id from the content key; `FileSummary.text_id` optional + `sha256`.
  `interaction/llm.py`: `OpenAIClientKwargs` (typing only). `ingestion/enrichment.py`: summarization groups
  gain `code`.
- **datastores** `tables/chunk.py` (columns, index, checks); `tables/access.py` (`cipher_content_datasets`);
  `postgres/repositories/chunk_retrieval.py`: `chunk_key_in`, `copies_of`, `file_key`, `has_chunks`; every
  text list, count, grouping, `shown_copies`, `exact_copy_texts`, `structure_texts`, `exclusion_texts` and
  the `file_id` filter use the content key; `summary_for(content_key=)`; `upsert_summary(text_id=, sha256=)`;
  `upsert_chunks` writes `sha256`. `postgres/repositories/extracted_text.py`: `_rehome_summaries` (called by
  `upsert_many` and `attach`). `base/retrieval.py`: `summary_for` signature. Elasticsearch: `indices.py`
  (`sha256`, `content_key` keywords), `repositories/text_chunk.py` (collapse, counts, RRF on `content_key`),
  `repositories/chunk_retrieval.py` (projection `content_key`, byte-keyed change feed, filters on `content_key`).
- **utils** `cipher/utils/images.py` (new, `images` extra: pillow, pillow-heif): `resized_jpeg`, `jpeg_data_url`.
- **orchestration** `summarize.py` rewritten around `summary_input` (text / table / code source / image),
  `file_content_key`, `READ_DIRECTLY` groups queued whole; `cli.py` help text. Base install gains
  `cipher-utils[images]`.
- **pyprompt** `runner.summarize(image_url=...)` (local Gemma image budget 560), `summarize/v1.md` (image and
  code rules, `has_image`, empty text). Typing fixes in `runner.py`, `schemas.py`, `settings.py`.
- **filetyper** `models/magic.py` (`ZIP_BASED_FILETYPES`, `_refine_zip`, `infer_bytes(name=)`), `models/main.py`,
  `compression.py` (typing), `data/registry.json` (`whl`), test in `tests/test_compression.py`.
- **API** `routes/files.py` (summary by content key), `utils.py` (`resized_image_response` uses `resized_jpeg`),
  `agent/citations.py` (`summary_citation`, `file_summary_citation`), `agent/tools.py`: copies only for texts;
  `search_text` filters `table` / `code` too; `read_file` returns the AI summary of a file without text;
  `search_images` adds images whose summary or OCR text has the query's words (keyword) to picture matches;
  `describe_data` counts summarized files as searchable. Datastores `postgres/repositories/file.py` `_has_chunks`
  and the Elasticsearch file `has_text` mean "text search can reach it" (chunked text or any summary), which also
  puts summarized code in the search page's filetype facet. `tables/extracted_text.py` and `tables/file.py`
  store a missing `metadata` as SQL NULL (`JSONB(none_as_null=True)`): JSON `null` broke search's metadata merge.
- **frontend** `features/files/api.ts` (`useFileText` returns null without a request when the file has no
  text), `features/files/types.ts` (`FileRecord.textId`, `FileSummary`), `features/files/components/file-summary.tsx`
  (hidden for groups that can't be summarized), `features/search/types.ts` (`textId` nullable),
  `features/datasets/request-types.ts` (`code` in groups), `app/(app)/tables/[sha256]/page.tsx`.

- **Search parity** Postgres chunk search applies `RetrievalQuery.min_similarity` (cosine, as Elasticsearch's
  kNN `similarity`); it was ignored before. `elasticsearch/repositories/file.py` re-projects files whose
  byte summary changed. `elasticsearch/write_through.py` marks tables written by raw SQL (`TextClause`), so
  summaries written through the API reach Elasticsearch at once; `_rehome_summaries` deletes the byte-keyed
  row with `delete(ChunkTable)` so its document goes too.

## Config, services, dependencies
`uv lock` picks up `cipher-utils[images]`. An LLM that takes images for image summaries (local Gemma 4 E4B does).

## Order
1. Schemas and the migration. 2. Datastores (Postgres, then Elasticsearch). 3. utils, pyprompt, orchestration.
4. API, then frontend. 5. If chunks are served from Elasticsearch, `cipher sync-search` (new mapping fields).

## Check it works
- `pytest analytics/filetyper/tests libs/cipher-orchestration/tests`.
- Summarize a `.py` file and a photo from their pages: a summary appears, `extracted_text` gains no row,
  `chunk.sha256` is set; keyword search for a word in the summary returns the file.
- Give the photo a text (OCR): its summary chunk now has `text_id` and no `sha256`.
- An archive's page shows no Summary section, and the viewer makes no `/files/{id}/text` request for it.
- Chat: "which script uploads reports?" answers from the code file's summary and cites the file; "a picture of
  a barn?" finds a summarized photo with no CLIP embedding.

## Gotchas
- Files typed before the filetyper change keep their old type (a wheel typed `zip` was unpacked).
- A zip-based format is recognised by its extension: a plain zip renamed `.jar` is not unpacked.
- Elasticsearch chunk documents need `content_key`: re-sync before serving chunk search from it.
