# Running analytics: the runbook

How to take a directory of files to a fully enriched dataset: which services to start, which `cipher`
commands to run, and in what order. How the pipeline works (dependencies, estimates, workers) is
[pipeline.md](pipeline.md); every command and option is in [cli.md](cli.md).

Two ways to run it:

- **From the app:** an admin queues steps from the dataset page's enrichment pipeline and
  `cipher worker` processes run them ([pipeline.md](pipeline.md) §4):
  ```bash
  cipher worker --pool cpu --slots 2    # each CPU host (LLM steps call the LLM service from here)
  cipher worker --pool gpu              # the GPU host: one step per GPU
  ```
- **From a terminal:** the commands below, in this order. A hand-run command and a worker-run step are
  the same thing.

Every command is re-runnable and picks up what is still pending.

---

## 0. Setup

```bash
set -a; source .env; set +a                      # DB, model dirs, LLM__* (see the README's Configuration)
alias cipher='uv run --package cipher-orchestration cipher'
cipher create-tables                             # once, on a fresh database
```

Each command installs the packages it needs on first use ([pipeline.md](pipeline.md) §4,
*Stage environments*).

| Needed by | Service | How |
|---|---|---|
| everything | Postgres (ParadeDB image: pgvector + pg_search + PostGIS) | `.env` `POSTGRES__*` |
| `ocr` (default `--engine indra`) | Indra OCR weights (~76 MB, CPU) | runs inside `cipher ocr`; once: `make download-indra` in `analytics/pyvllm` |
| `ocr --engine jina` | pyvllm's `ocr` model (jina-ocr-v1 on vLLM, :8010, GPU) | nothing to start: `cipher ocr` starts and stops it. Once: `make install && make download` in `analytics/pyvllm` |
| chat, `extract-llm`, `--extractor llm`, `extract-events --llm`, `extract-signatures`, `summarize` | an LLM endpoint | local: `pyvllm up llm` (Gemma 4 E4B, :8008), kept running; `LLM__PROVIDER=local`, `LLM__MODEL`, `LLM__API_KEY`. Hosted providers via `LLM__*` |
| `translate`, and translation from search hits / the viewer | pyvllm's `translate` model (Gemma 4 E4B, :8012, GPU 0) | `cipher translate` starts and stops it; for on-request translation keep it up with `pyvllm up translate`. It needs most of GPU 0, so it and `ocr` take turns |
| models | local checkpoints | `TEXT_EMBEDDING_MODEL_DIR`, `IMAGE_EMBEDDING_MODEL_DIR`, `FACE_MODEL_DIR`, `GLINER_MODEL_DIR`, `NERD_MODEL_DIR`, `EASYOCR_MODEL_DIR` |
| `sync-search` | Elasticsearch | only if a repository is on it ([datastores.md](datastores.md)) |

The API (`make start`) isn't needed to run the pipeline, only to review the results.

## Order at a glance

```mermaid
flowchart LR
  subgraph Stage
    A[create-dataset] --> B[load-files] --> U[extract-archives]
  end
  subgraph Text
    C["extract-text<br/>(records image-based pages)"] --> D[ocr] --> E[embed-text]
    C --> X[extract-images]
  end
  subgraph Images
    F[embed-images]
    G[extract-locations]
    H[detect-faces] --> I[match-faces] --> J[cluster-faces]
    F --> K[find-emblems] --> L[match-emblems]
  end
  subgraph Mentions
    K[extract-selectors]
    L[extract-entities / extract-llm]
    M[extract-events]
    N[extract-contact-entities]
    O[extract-signatures]
  end
  subgraph Resolve
    P[resolve-entities] --> R[resolve-event-links]
    S[extract-relationships]
  end
  U --> C
  C --> F & G & H & N
  X -. if both run .-> F & H
  F -- "has text" gate --> D
  C --> K & L & M & O
  K & L --> S
  K & L & N & O --> P
  M --> R
```

Attachments and archive members only exist once `extract-text` has unpacked and parsed emails, so
every file analytic runs after it. Run `extract-images` when the dataset has PDF or Office files (it is
cheap): the image steps then cover the images inside documents too. They wait for it when both are
requested but never require it. `detect-plates` is optional. After that the text and image tracks are independent and can run at
the same time (on separate GPUs).

## 1. Stage

```bash
cipher create-dataset --name rag --description "..."
cipher load-files /data/rag --dataset-name rag          # or s3://bucket/prefix/; --include/--exclude globs
cipher extract-archives --dataset-name rag              # optional: extract-text runs it first
cipher estimate --dataset-name rag --device cuda        # optional: ETA per analytic
```

Archive details (7-Zip, the sandbox, passwords, limits) are in
[`analytics/pyarchive`](../analytics/pyarchive/README.md). In short: 7z / rar / iso need `7zzs` at
`~/.local/share/cipher/bin/7zz` (or `SEVENZIP_PATH`); known passwords go in
`~/data/cipher/archive-passwords.txt`; a missing tool fails the archive with what to install, and the next
run picks it up.

## 2. Text track

| # | Command | Notes |
|---|---|---|
| 2a | `cipher extract-text --dataset-name rag` | Unpacks archives, parses emails (attachments become child files) and unpacks again until nothing new turns up, then documents (xberg). Records each PDF's **image-based pages** for 2b. |
| 2b | `cipher ocr --dataset-name rag` (after 3a) | Reads image-based PDF pages and text-bearing images, merging page by page into the extracted text. |
| 2c | `cipher embed-text --dataset-name rag --model-dir $TEXT_EMBEDDING_MODEL_DIR --device cuda` | Chunks for keyword, semantic and entity search ([search.md](search.md)). `--max-pages N` limits very long documents. |
| 2d | `cipher detect-language --dataset-name rag` | Language per chunk (CPU, ~2 min for 75k chunks; needs `~/models/fasttext/lid.176.bin`): search's language filter, and what translation sends. |
| 2e | `cipher translate --dataset-name rag` (optional) | Non-English text into English ahead of time; otherwise hits and files are translated when someone asks ([translation.md](translation.md)). |

### OCR

**Which pages.** A PDF page is *image-based* when its text layer has fewer than 20 word characters
(`--min-chars`), e.g. a scan carrying only a Bates stamp. Those pages go to the model; the rest keep
their text layer (`--force` OCRs every page). Every image and TIFF frame is read.

**The image gate.** Images first pass zero-shot CLIP over the embeddings from `embed-images`: the share
of probability on text-bearing tags (screenshot, scanned document, receipt, …) is stored as the image's
`has_text` tag score, and only images at or above `--clip-threshold` (0.5) are read. `--all-images`
turns the gate off. Filtered-out images stay unqueued, so a later run can still reach them. An analyst's
`has_text` label overrides the model: tagging an image `has_text` queues OCR for it at once (read on the
next run, whatever its score), and labelling any file not `has_text` (or removing its last OCR block as
"Not text") keeps OCR off it, `--all-images` included. Images tagged `blank` (one flat colour or fully
transparent, found by `embed-images` and `detect-faces`) are left out unless labelled `has_text`. The gate
matters: jina-ocr-v1 *describes* a photo with no text instead of returning nothing.

**Output.** One extracted text per file: PDF pages merged into the existing row, images get a new row.
`DocumentMetadata.ocr_pages` / `ocr_model` record provenance; tables become structured tables; figures
(`--figures`, jina only) get a box and a caption kept out of the text. Written files are re-queued for
`embed-text`; mention steps re-queue only files that had no text before. Content-identical files are
OCR'd once. A page that makes the model loop is cut back to one copy and counted as "cut short".

**Choosing an engine** (`--engine`, request form **OCR → Engine**):

| | `indra` (default) | `jina` |
|---|---|---|
| Model | Indra OCR: line detection + small CTC recogniser + reading order, ONNX | jina-ocr-v1, a vision-language model writing markdown |
| Runs | CPU, in-process (`--workers`); pool `cpu` | GPU, behind pyvllm's vLLM (:8010), started and stopped by the step; pool `gpu` |
| Speed | ~5.5 pages/s with `--workers 8` on a 20-thread box | 5.6 pages/s on one RTX 3090, 10.5 on two (dense scans) |
| Accuracy (translation eval, 2026-12-09) | Russian print 3.2% character errors; Russian / Farsi articles 94.5% / 96.6% words right | 1.6%; 97.3% / 96.6% |
| Where text sits | yes: each block and line with its box (`extracted_text.layout`), so translated previews draw English in place and analysts can fix a block | no: text only |
| Best at | clean printed scans and screenshots in Latin, Cyrillic, Greek, CJK, Arabic/Persian/Hebrew, Indic, Thai, Georgian, Armenian, Ethiopic | degraded scans, phone photos of paper, handwriting, complex tables, mixed layouts |
| Weak at | handwriting, degraded scans, unruled tables, charts; Syriac, Tibetan, Mongolian | throughput with no free GPU; can loop on a page |
| Licence | code Apache-2.0; weights OpenRAIL-M (free under $20M funding/revenue) | CC BY-NC 4.0 (non-commercial without a Jina agreement) |

Most data → `indra` (the default). Poor scans, handwriting, tables you'll rely on, and no need for
translated previews or box corrections → `jina`. A file already OCR'd is not read again by the
other engine. Last resort without either: `extract-text --ocr-backend easyocr` OCRs image-based pages
inline (much weaker on poor scans) and you skip `ocr`.

## 3. Image track

| # | Command | Notes |
|---|---|---|
| 3 | `cipher extract-images --dataset-name rag` | The images inside PDFs, Office and OpenDocument files become child files (CPU, 8 processes; `rag`: 2,366 images from 317 of 558 documents in about 10 s, xberg text on the same documents about 17 s). A vector-only EMF / WMF needs LibreOffice (`soffice`). |
| 3a | `cipher embed-images --dataset-name rag --model-dir $IMAGE_EMBEDDING_MODEL_DIR --device cuda` | CLIP embeddings for image search; also feeds the OCR gate. |
| 3b | `cipher extract-locations --dataset-name rag` | EXIF GPS → map points. No model. |
| 3c | `cipher detect-faces --dataset-name rag --model-dir $FACE_MODEL_DIR --device cuda` | Faces, embeddings, quality score. |
| 3d | `cipher match-faces --dataset-name rag` | Pending face → person matches. Useful once people exist. |
| 3e | `cipher cluster-faces --dataset-name rag` | Groups the remaining faces into unnamed persons. |
| 3f | `cipher detect-plates --dataset-name rag --device cuda --limit 200` (optional) | License plates on vehicles (models in `~/models/blackbox`, `PYALPR__*`). Review the sample, then drop `--limit`. |
| 3h | `cipher find-emblems --dataset-name rag` | Logos, crests and seals among the images, read by the local vision model ([emblems.md](emblems.md)). Needs 3a and the `llm` server. |
| 3i | `cipher match-emblems --dataset-name rag` | Owner proposals for emblems (by name and look); re-run after assigning some. |
| 3g | `cipher read-identity-documents --dataset-name rag` | Identity documents (needs 2b OCR, 3a and the `llm` server; after 3c so portraits link). Looks again for portraits face detection missed. |

`link-face-cooccurrence` runs after 3d/3e on its own; re-run it after reviewing faces. Image tags:
label in the app (Annotate), then `train-image-heads` and `score-image-heads`.

## 4. Mentions (after 2a; after 2b if you OCR)

OCR'd text is only seen by steps that run after it.

| Command | Produces |
|---|---|
| `cipher extract-selectors --dataset-name rag` | email header participants + phones, emails, IBANs, websites, … |
| `cipher extract-entities --dataset-name rag --extractor gliner --gliner-model-dir $GLINER_MODEL_DIR --device cuda` | person / organization / location names + relations. Extractors: `nerd` (default), `gliner`, `llm` |
| `cipher extract-events --dataset-name rag` | `.ics` → events. `--llm` adds email bodies behind a GLiNER gate ([entities.md](entities.md) §5). Events are not graph nodes until an analyst adds one (**Add to graph** on the event) |
| `cipher extract-contact-entities --dataset-name rag` | vCards → contacts → mentions |
| `cipher extract-signatures --dataset-name rag` | each sender's email signature ([entities.md](entities.md) §7); run `extract-entities` first |

`cipher extract-llm --dataset-name rag --concurrency 16` does LLM entities **and** events in one call per
email. It is slow (a mailbox is an overnight job) and refuses more than 15,000 files without `--yes`; try
`--limit 200` first.

## 5. Resolve

| # | Command | Notes |
|---|---|---|
| 5a | `cipher extract-relationships --dataset-name rag` | directed `emailed` edges between addresses, plus mailing-list and distribution-list groups. Needs no resolution. |
| 5b | `cipher resolve-entities --dataset-name rag` | the whole resolution stage, incl. places and event links ([entity-resolution.md](entity-resolution.md)) |
| 5c | `cipher graph-analytics --dataset-name rag` | communities, centrality, layout for the graph page ([entities.md](entities.md) §4) |
| 5d | `cipher profile-dataset --dataset-name rag` | the dataset page's overview |

`resolve-locations` and `resolve-event-links` run inside 5b; run them alone after adding a custom place
or after `extract-events`.

## 6. Review (the app)

Start `make start` and the frontend. The dataset page shows progress per step. Then, on **Entities**:
**Verify** (auto-created entities and their possible duplicates), then **Resolve** (names still without
an entity), then the **Email signatures** tab. Then **Faces / Persons** and **Events**. After a batch of
decisions, re-run `resolve-entities` (folded names send old spellings to the survivor) and
`link-face-cooccurrence` after face review.

## Full copy-paste (GPU box, GLiNER NER, no LLM)

```bash
D=rag
cipher create-dataset --name $D
cipher load-files /data/$D --dataset-name $D
cipher extract-text  --dataset-name $D
cipher extract-images --dataset-name $D
cipher embed-images  --dataset-name $D --model-dir $IMAGE_EMBEDDING_MODEL_DIR --device cuda
cipher ocr           --dataset-name $D
cipher embed-text    --dataset-name $D --model-dir $TEXT_EMBEDDING_MODEL_DIR --device cuda
cipher extract-locations --dataset-name $D
cipher detect-faces  --dataset-name $D --model-dir $FACE_MODEL_DIR --device cuda
cipher match-faces   --dataset-name $D
cipher cluster-faces --dataset-name $D
cipher read-identity-documents --dataset-name $D
cipher find-emblems  --dataset-name $D
cipher extract-selectors --dataset-name $D
cipher extract-entities  --dataset-name $D --extractor gliner --gliner-model-dir $GLINER_MODEL_DIR --device cuda
cipher extract-events    --dataset-name $D
cipher extract-contact-entities --dataset-name $D
cipher match-emblems --dataset-name $D
cipher extract-relationships --dataset-name $D
cipher resolve-entities  --dataset-name $D
cipher graph-analytics   --dataset-name $D
cipher profile-dataset   --dataset-name $D
cipher stats --dataset-name $D
```

## Redo and maintenance

| Situation | Run |
|---|---|
| OCR added or redone | `ocr` → `embed-text` (OCR re-queues what it rewrote); mentions extracted before it need `reset-entities` + step 4 |
| Changed chunk size or embedding model | `reset-text` → `extract-text` → (`ocr`) → `embed-text`, then re-run mentions (offsets moved) |
| Re-extract entities / selectors | `reset-entities` → step 4 → step 5 (manual entities kept); or `extract-entities --rescan` to keep resolutions |
| Re-extract events | `reset-events` → `extract-events` → `resolve-event-links` (manual / verified / added-to-graph kept) |
| Undo face matches / clusters | `match-faces --reset`, `cluster-faces --reset [--reset-verified]` |
| Changed normalization code | `rekey` ([cli.md](cli.md#after-changing-normalization-code-rekey)), then `resolve-entities` after a names re-key |
| Changed filetyper | `rekey --filetypes` → `extract-archives` → `extract-text` |
| Added archive passwords | `extract-archives` (archives with encrypted members are retried) → `extract-text` |
| A step failed on some files | `retry-failed <analytic>` → re-run the step |
| Fix one file's text or type | admin text / filetype correction ([pipeline.md](pipeline.md) §6) |
| Using Elasticsearch | `sync-search` after pipeline steps |

Messages (SMS / chat dumps) are paused: their workflows are out of the pipeline; the `message` table and
search API remain.
