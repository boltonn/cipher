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
`Wexley` came back. Apostrophes inside a word (`O'Brien`, `Wexley's`) are kept. Name keys
fold quotes too (`normalize_name`). To re-run old texts after a fix like this, use
`cipher extract-entities --rescan --matching '<regex>'` to rescan only the texts it changes.

## Run

```
NERD_MODEL_DIR=~/nerd/deps/nerd-c28-v0   # or a HuggingFace id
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

## Training

`src/nerd/data/` holds the dataset processors (OntoNotes v5, MultiNERD, UNER,
DeepPavlov). Install the `train` extra and see `nerd.data.summary`.
