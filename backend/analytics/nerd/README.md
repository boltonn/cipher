# nerd

Supervised multilingual NER for the CIPHER entity layer: a fine-tuned
transformers **token-classification** model (XLM-RoBERTa family, WikiNeural, or a
locally-trained `nerd-*` checkpoint). Ported from the standalone `nerd` repo into
the `analytics/*` workspace pattern.

## When to use it vs. the alternatives

| service | model style | best at |
|---|---|---|
| `pyselectors` | deterministic (regex + checksums) | phone, email, IBAN, IMEI, passport |
| `pygliner` | zero-shot (GLiNER2.5) | long-tail / ad-hoc types **and relations**, no training data |
| **`nerd`** | supervised / fine-tuned | high-precision **standard** types (person / organization / location / date / …) where labelled data exists |

`extract-entities` takes an `--extractor` switch; all three emit the shared
`cipher.schemas.spans.EntitySpan`.

## What the model sees

Before inference, URLs, email addresses and quotes that aren't inside a word are blanked
char-for-char (`_mask` in `model.py`), so every span offset still indexes the original text.
A quote around a name is never part of it, but the model tags a word by its first sub-token:
in `'Greg Wexley'` that sub-token was the quote, so the first name was dropped and only
`Wexley` came back. Apostrophes inside a word (`O'Brien`, `Wexley's`) are kept. Other
punctuation glued to a word (`(Greg`, `[Greg`, `-Greg`) is left in the text: a word takes its
tag from its first sub-token holding a letter or digit, not from the punctuation piece. Name keys
fold quotes too (`normalize_name`). To re-run old texts after a fix like this, use
`cipher extract-entities --rescan --matching '<regex>'` to rescan only the texts it changes.

## Run

```
MODEL_DIR=/path/to/models   # holds nerd-canon-v3; or NERD_MODEL_DIR=<folder or HuggingFace id>
NERD_MODEL_DEVICE=cuda                    # ~60x CPU; fp16 by default (NERD_MODEL_DTYPE)
nerd-api                                  # POST /infer {text, threshold?}, POST /infer/batch {texts, threshold?}
```

`infer_batch` pools every text's 512-token windows, length-sorts them and packs
them into shared passes (`NERD_MAX_BATCH_TOKENS`, default 16384). On a 3090 it is
compute-bound (~76k tok/s fp16), so `torch.compile` (+7%) and TensorRT aren't
worth their complexity. Parity vs CPU fp32 on 400 `rag` texts: fp32 batched
100%, fp16 99.93% (borderline spans only), bf16 98.98% -- don't use bf16.

The HF pipeline's `entity_group` labels are normalized and mapped to ontology
types via `nerd.labels` (`PERSON`/`PER` → person, `ORG` → organization,
`GPE`/`LOC`/`FAC` → location, everything else passed through as a raw label).

Decoding pools sub-word predictions to whole words first (`NerdModel._pool_words`,
HF's `"first"` aggregation) before BIO-merging -- this is what keeps a mid-word
tag flip (e.g. "Delaware" as "Dela"+"ware") from truncating the span. Measured
on real + gold data, the model's confidence is already well-calibrated at the
default `threshold=0.5` (88-99% precision across languages) -- raising it buys
almost no precision and steadily costs recall, so leave it at 0.5.

## Gold texts

`labeling-guide.md` defines every label and its boundaries (addresses especially); it is both the
reviewer's guide and the local LLM labeller's instructions. `scripts/gold.py select` picks emails
from a dataset by Gmail category (`SHARES`: 60% personal, 25% receipts / updates, 15% promotions /
social; spam and uncategorised mail left out), always keeping texts an analyst already corrected or
checked, and copies their files into a folder, loaded as a sample dataset (`nerd-gold`; its texts and mentions are shared with the source
dataset, and `corpus.py` never trains on them). Review each text in the app's text view and press
"Mark mentions checked" (`extracted_text.date_mentions_checked`); `gold.py export --dataset nerd-gold`
writes the checked texts to `~/data/ner/gold/gold.jsonl` (real data -- never in the repo) and `gold.py score` reports exact/overlap P/R/F1 per label for nerd
run as the pipeline runs it, or for another labeller's spans (`--predictions`).

`address-formats.md` records how addresses are really written in each target country (orders, terms,
postcodes, Latin forms, dirty variants, sources); `nerd.data.world_addresses` generates fakes from it.

## Training data from real text

Everything runs on local models only, and the real and swapped text stays under `~/data/ner`:

1. `scripts/corpus.py --dataset rag` exports distinct texts, dropping repeated templates after 3
   (SimHash) and the gold texts. `--eml-dir ~/data/enron --sample 6000 --exclude <stems>` reads a public
   corpus from disk instead (Enron, corpus `enronllm`), leaving out an eval set's emails.
2. `scripts/llm_label.py` labels them with the local LLM (resumable).
   `scripts/classify_orgs.py` then has it sort every organization-labelled name into organization,
   product (`product.name`: a named offering beyond the company's own name, e.g. `Amazon Alexa`; the
   company's name stays an organization even when it means its service), person, place or not a name.
3. `scripts/synth.py swap` replaces every person, organization and address with a fake of the same shape
   (`nerd.data.pii_swap`). Faker supplies the parts, drawn from about 30 locales. The real span sets the
   form: casing, initials, digit counts, `St`/`Street`, units, separators and line breaks. Real name words
   left outside spans are swapped too, emails and URLs are blanked as nerd does at inference, and digit
   runs of 6 or more are randomized. With `--org-kinds` the organization spans are first relabelled by
   `classify_orgs.py`; products keep their real names, and a name labelled once (or often enough across
   the corpus, `--orgs-out`/`--products-out`) is labelled wherever it stands alone.
4. `scripts/translate_marked.py` translates a sample into each target language. Spans are wrapped in
   `<per>`/`<org>`/`<loc>`/`<adr>` tags after person names become that language's names and addresses
   become that country's addresses. Each name word is swapped in place, so the original's form stays:
   `Surname, Given` order, initials, ALL CAPS or lower case, dots and spacing. Names and address come from one
   country per text; where Faker has no fitting locale (Serbian, Macedonian, Belarusian, Kazakh, Arabic by
   country) they come from `src/nerd/data/regional_names.json`, made by `scripts/regional_names.py`. A translation is kept only if every tag comes back, with person and
   address contents unchanged.
5. `scripts/synth.py bio` writes training-repo rows: whitespace words (Chinese per character),
   ≤250 words cut at paragraph breaks, never inside a span.
6. `scripts/insert_fakes.py` adds exact-label rows from public Enron emails: the local LLM rewrites each
   with a cast of fakes (people, a public brand and often one of its products, a fake company, places, an
   address) and one hard addition (a multi-line email signature with Phone/Fax lines, a "Surname, Given"
   header, a forwarded Lotus Notes header, a form, an order line). Lotus Notes routing (`/HOU/ECT@ECT`) is kept
   as written and never labelled, only the name before it, and each fake is written in the form of the name
   it replaces (casing, `Surname, Given`, initials); rows go through `synth.py bio --corpus enronfake`.

Run it with `uv run --no-sync --offline --with faker ...`, since Faker is not a dependency.

## Training

`src/nerd/data/` holds the dataset processors (OntoNotes v5, MultiNERD, UNER,
DeepPavlov). Install the `train` extra and see `nerd.data.summary`.
