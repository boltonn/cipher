# nerd training data: integration notes

**Built** 2026-12-15: gold set, local LLM labeller, corpus export, PII swap, world address generator, marked
translation, training rows. How it works: `analytics/nerd/README.md` (Gold texts; Training data from real text).

## What it adds
A way to measure and retrain `nerd` on the deployment's own text: a labeling guide shared by reviewers and the
labelling LLM, a stratified gold set reviewed in the app, a scorer that runs nerd the way the pipeline does, and
a local-LLM labeller whose output scores the same way, and a pipeline that turns a whole dataset into
PII-swapped, partly translated training rows for the training repo.

## Requires in the target
`nerd` (with `NerdModel.infer_batch`), the in-text mention editor, `pyprompt.offsets.OffsetResolver`, an
OpenAI-compatible **local** model server (`LLM__BASE_URL`, `LLM__MODEL`, `VLLM_API_KEY`). Never point the
labeller at a hosted API: it sends real text.

## Data model
`extracted_text.date_mentions_checked` (timestamptz, null = not checked), migration
`0123_text_mentions_checked.py` (2026-12-20): set by "Mark mentions checked" in the file text view, cleared by
undoing it. Checking also sets `is_mentions_corrected` + `mentions_reviewed_by` (re-runs keep the mentions);
unchecking leaves those. `is_mentions_corrected` alone flips on the first fix, so it can't mean "fully reviewed".

## Files
- New: `analytics/nerd/labeling-guide.md`, `analytics/nerd/address-formats.md`, `analytics/nerd/scripts/gold.py`
  (`select` / `export [--all]` / `score [--predictions]`), `analytics/nerd/scripts/llm_label.py`,
  `scripts/corpus.py`, `scripts/synth.py` (`swap` / `bio`), `scripts/translate_marked.py`,
  `src/nerd/data/pii_swap.py`, `src/nerd/data/world_addresses.py`, `src/nerd/data/bio_rows.py`,
  `tests/test_synth.py`.
- Training repo (`~/nerd`, outside git): `data/build_corpus.py` `CORPUS_META` gains `"ragllm": ("llm", ...)`.
- Checked texts (2026-12-20): schema `ExtractedText.date_mentions_checked`, table column, postgres
  `ExtractedTextRepository.set_mentions_checked`; API `FileText.date_mentions_checked` and
  `PUT /files/{id}/text/mentions-checked {isChecked}`; frontend `FileText.dateMentionsChecked`,
  `filesService.setMentionsChecked` + `useSetMentionsChecked` (`features/files/api.ts`) and the "Mark mentions
  checked" button (`features/files/components/mentions-checked-button.tsx`), shown in `file-workspace.tsx`
  (text mode) and, since 2026-12-21, in the Search/Text preview (`features/search/components/preview-pane.tsx`,
  text view with entities on). `gold.py select` copies files into a sample folder,
  `gold.py export --dataset`; `corpus.py --gold-dataset` (default `nerd-gold`) replaces the checklist.
- Checked filter (2026-12-20): `FileBrowserRequest.is_mentions_checked` (`GET /datasets/{id}/browse?isMentionsChecked=`,
  true = checked, false = text not yet checked, files without text left out) via `_mentions_checked` in postgres
  `repositories/file.py`; frontend `FileBrowserRequest.isMentionsChecked` and the "Mentions" filter pill on the
  dataset page's file table (`dataset-file-browser.tsx`; choosing it switches to Table view, Tree view clears it).
- Search filter (2026-12-20): `ChunkFilters.is_mentions_checked`; postgres `chunk_retrieval.py` looks the checked
  texts up first (`checked_texts`) and adds them as a kept list (`checked_texts`) or to `_dropped_texts`, and
  returns no results at once when "checked" is asked with none checked. Never put a subquery on `extracted_text`
  in `_index_scope`: pg_search segfaulted on `c.text_id = ANY(ARRAY(SELECT ...))`, Postgres restarted and the
  BM25 index needed `REINDEX INDEX CONCURRENTLY ix_chunk_text_bm25`. Migration `0124_text_mentions_checked_index`
  (partial index on `date_mentions_checked IS NOT NULL`). Frontend: `SearchFilters.isMentionsChecked` and the
  optional "Mentions checked" pill in `search-filters-bar.tsx`. Elasticsearch search does not support it (the
  chunk documents don't carry the checked date).
- Changed: `analytics/nerd/src/nerd/model.py` (`_pool_words(text, ...)`: a word's tag comes from its first
  sub-token with a letter or digit), `analytics/nerd/tests/test_spans.py`, `analytics/nerd/README.md`.

## Config
Faker (offline from the uv cache: `--with faker`), the GeoNames `cities15000.zip` already in
`libs/cipher-places/data/src` (native town names for the address generator).

## Order and checks
`gold.py select --dataset <name>`, `cipher create-dataset --name nerd-gold`, `cipher load-files <sample dir>
--dataset-name nerd-gold`, `cipher extract-text --dataset-name nerd-gold`, review + "Mark mentions checked" in the
app, `gold.py export --dataset nerd-gold`, `gold.py score`; then
`llm_label.py gold.jsonl --out llm.jsonl` and `gold.py score --predictions llm.jsonl`. On rag (200 texts, one
3090) Gemma 4 E4B labels ~4.5k chars/s with 1,500-char pieces.
Then `corpus.py` -> `llm_label.py` -> `synth.py swap` -> `translate_marked.py` -> `synth.py bio --lang <l>` per
file -> `build_corpus.py` -> train from the current checkpoint into a new directory. On rag: 24,299 texts after
removing repeated templates; about 80% of marked translations keep every tag. Check the swap on a sample: real
person-name words still present after the swap were 23 of 1,105, mostly common names (David, Jones) that Faker happened to draw again.
