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
None. Gold progress is a checklist file (`~/data/ner/gold/checklist.md`); `extracted_text.is_mentions_corrected`
flips on the first fix in a text, so it can't mean "fully reviewed".

## Files
- New: `analytics/nerd/labeling-guide.md`, `analytics/nerd/address-formats.md`, `analytics/nerd/scripts/gold.py`
  (`select` / `export [--all]` / `score [--predictions]`), `analytics/nerd/scripts/llm_label.py`,
  `scripts/corpus.py`, `scripts/synth.py` (`swap` / `bio`), `scripts/translate_marked.py`,
  `src/nerd/data/pii_swap.py`, `src/nerd/data/world_addresses.py`, `src/nerd/data/bio_rows.py`,
  `tests/test_synth.py`.
- Training repo (`~/nerd`, outside git): `data/build_corpus.py` `CORPUS_META` gains `"ragllm": ("llm", ...)`.
- Changed: `analytics/nerd/src/nerd/model.py` (`_pool_words(text, ...)`: a word's tag comes from its first
  sub-token with a letter or digit), `analytics/nerd/tests/test_spans.py`, `analytics/nerd/README.md`.

## Config
Faker (offline from the uv cache: `--with faker`), the GeoNames `cities15000.zip` already in
`libs/cipher-places/data/src` (native town names for the address generator).

## Order and checks
`gold.py select --dataset <name>`, review + tick in the app, `gold.py export`, `gold.py score`; then
`llm_label.py gold.jsonl --out llm.jsonl` and `gold.py score --predictions llm.jsonl`. On rag (200 texts, one
3090) Gemma 4 E4B labels ~4.5k chars/s with 1,500-char pieces.
Then `corpus.py` -> `llm_label.py` -> `synth.py swap` -> `translate_marked.py` -> `synth.py bio --lang <l>` per
file -> `build_corpus.py` -> train from the current checkpoint into a new directory. On rag: 24,299 texts after
removing repeated templates; about 80% of marked translations keep every tag. Check the swap on a sample: real
person-name words still present after the swap were 23 of 1,105, mostly common names (David, Jones) that Faker happened to draw again.
