# Scale architecture (AWS + EKS)

Not built. This doc is the target design for running CIPHER at:
- **Steady inflow:** hundreds of thousands of files a day, mostly documents.
- **Corpus:** grows to hundreds of millions of files.
- **Freshness:** files are keyword-searchable within minutes.
- **Downtime:** close to none.
- **Manual work:** only wiring up a new dataset.

**Decided:** AWS GPU instances, EKS, a licensed Elasticsearch, and gated + on-demand LLM steps.

All rates below come from `enrichment_run` (`cipher rates`) on the dev box (20 vCPU, 2× RTX 3090, 551k files, 91% email). Rows marked *assumed* need measuring on a document-heavy dataset before anyone buys hardware.

## 1. What breaks today at this scale

| Today | Problem at 100M+ files |
|---|---|
| `load_files` keeps every staged path in a Python set, reads each S3 object in full to hash it, and lists S3 in one stream | Memory, S3 GET cost, a listing that takes hours |
| `enrichment`: one row per file per step, queued one ORM row at a time | ~1.2B rows / 0.8 TB per 100M files; progress is a GROUP BY over all of it |
| `extracted_text.content` + `chunk.text` + float vectors in Postgres | Text stored twice; ~13 TB of chunk heap per 100M files |
| Whole-dataset steps (`resolve-entities`, `graph-analytics`, `cluster-faces`, `extract-relationships`, …) | A file isn't finished until a sweep over the whole dataset runs |
| One Postgres for queue, heartbeats, progress polling and API reads | Contention |

## 2. Datastore metrics

**Measured per unit** (Postgres sizes include indexes):

| Unit | Measured | Notes |
|---|---|---|
| `file` row | 1.7 KB | |
| `extracted_text` row | ~1.7× its content | |
| `chunk` row (PG) | 9.8 KB | 4.1 KB of that is the float vector; avg 786 chars |
| chunk doc (ES) | **31.6 KB** | Should be ~7 KB. Vectors kept in `_source` or unmerged segments; fix before sizing |
| `mention` row | 590 B PG (30% of that is its 8 indexes), 700 B ES | |
| `enrichment` row | 660 B | ~12 per file once every step runs |
| Text per file | email 1.7k chars, **document 13.9k** | |
| Chunks per file | email ~2.2, **document 18** | |
| Mentions per file | email 17, **document 63**, table 785 | |
| Entities / relationships per file | 0.42 / 0.59 | Single corpus after resolution; grow sublinearly |
| Unique sha256 share | 99.7% (email) | Document dumps repeat more. Dedup saves that share of every step |

**Projection for 100M files, 70% documents / 30% email** (*assumed mix*). That is ~10.3k chars, 13.4 chunks and 49 mentions per file.

| Store / table | Rows | Size | Decision |
|---|---|---|---|
| `file` | 100M | ~170 GB | Postgres, partitioned |
| `extracted_text.content` | 100M | ~1.75 TB PG → ~0.3 TB zstd | **S3**, keyed by sha256 |
| per-file step state | 1.2B rows | ~0.8 TB | **Bitmask** on `file` (~0.8 GB) |
| chunk text + vectors | **1.34B** | PG ~13 TB; ES ~8 TB (+ replica) | **ES primary**; thin PG `chunk` (~130 GB) for `mention.chunk_id` |
| `mention` | **4.9B** | ~2–2.9 TB | Postgres until the decision gate (below) |
| `entity` / `entity_relationship` | ≤ 42M / ~59M | ≤ 110 GB | Postgres. ~1% of mention volume |
| BBQ vectors in ES page cache | 1.34B | ~190 GB RAM | e.g. 6 data nodes × 64 GB |

**Mentions decision gate.** Stay on partitioned Postgres while the 30M-file benchmark meets both of these:
- Verify/Resolve, entity dossier and entity-aware search stay under p95 1 s.
- Ingest keeps up at 10× burst.

Past that (~5B rows):
- Unreviewed mention detail moves to ES (the ES `mention` repository exists) plus S3 parquet for analytics.
- Postgres keeps reviewed/edited mentions, `entity_name_key` counts and per-entity file counts.

**Levers to measure before any backfill:**
- Chunk length 786 → ~2,000 chars: 2.5× fewer chunks.
- Matryoshka 1024 → 512 dims: half the floats.
- The ES `_source` fix.
- sha256 dedup share.

## 3. Architecture

```
S3 landing ──S3 event / Inventory──▶ SQS ingest ─▶ stager (hash, filetype, COPY file rows)
                                                       │ router publishes next steps (outbox)
             ┌──────── SQS queue per analytic (fair by dataset, one shared DLQ) ────────┐
             ▼                    ▼                     ▼                     ▼
   CPU workers              sandbox worker         GPU callers → model    LLM callers → vLLM
   extract-text, Indra OCR, archives (no egress)   services: clir, nerd,  events (Gemma 4),
   selectors, tables, …                            gliner, face, setfitcv signatures
                         (user requests: API → model service directly → write back)
             ▼
   Postgres (RDS)                Elasticsearch (ECK)          S3 derived
   metadata, mentions, graph,   chunks text+BBQ vectors,     text by sha256, archive
   step state, RLS, outbox      file + chunk docs (JSON),    members, thumbnails
                                images, faces
             ▼
   resolution sweeper (new unresolved names) + scheduler (graph, face clusters)
             ▼
   API (CPU; read replica + ES) ── frontend
```

### Storage
- **S3:**
  - `landing/` holds the source data, read in place (`file.uri`).
  - `derived/` holds `OutputStore` blobs and `text/<sha[:2]>/<sha256>.zst`.
  - Use Intelligent-Tiering.
- **Elasticsearch (ECK, licensed)** is the *primary* store for chunk text and vectors, file search, images and faces.
  - The embed consumer writes to it directly. It is no longer filled by `sync-search`.
  - `bbq_hnsw`, with ILM rollover behind the existing `cipher-{name}-{stamp}` aliases.
  - Chunk docs carry `dataset_ids` and `entity_ids`.
  - Document-level security as defence in depth.
- **Postgres (RDS 16, Multi-AZ, PostGIS + pgvector + pg_trgm)** is the system of record:
  - It holds datasets, file metadata, step state, mentions, the entity graph, events, locations, tags, users, RLS and the outbox.
  - Partition per [dataset-partitioning.md](dataset-partitioning.md). Its pg_search TopN risk goes away once text ranking is in ES.
  - Add one read replica.
  - If pg_search must stay, run ParadeDB with Patroni on EC2 instead of RDS.
- **Neo4j:** an optional graph read model, as today.

## 4. Orchestration

**Choreography, not a central workflow engine.** Every consumer finishes its batch, commits its results and an **outbox** row in one Postgres transaction, then a relay publishes the next messages. The DAG is the one that already exists: `ENRICHMENT_DEPENDENCIES` plus the per-step filetype gates in `DEFAULT_FILETYPE_GROUPS` (`libs/cipher-schemas/.../ingestion/enrichment.py`) and `step_requirements` (`.../ingestion/run_plan.py`).

Why not Step Functions or Temporal:
- **Step Functions:** a per-file state machine at 300k files/day × ~15 transitions is ~4.5M transitions/day. That is ~$110/day at Standard pricing, and it adds a second source of truth for status.
- **Temporal:** another cluster to operate.

SQS for the same work is ~50k messages/day (100 files per message), close to free. The DAG never needs a branch or a long-lived human wait inside the ingest path. Reviews happen after ingest.

How a file moves:
1. An S3 `ObjectCreated` event, or a line from an S3 Inventory manifest for existing data, lands in `cipher-ingest`.
2. The **stager**:
   - batches ~1000 keys;
   - reads `ChecksumSHA256` or stream-hashes;
   - types each file from its first bytes;
   - writes the rows with `COPY … ON CONFLICT DO NOTHING`;
   - writes outbox rows for the first steps.
3. The **relay** publishes outbox rows to each next step's queue, with the dataset as `MessageGroupId` (§5), then deletes them. An outbox row is one per *batch* (≤100 files), not per file, and lives for seconds, so the table holds a few thousand rows at most; per-file state is only the `file.steps_done` bits.
4. A **step consumer** (`cipher consume <step>`):
   - receives up to 10 messages (≤100 file IDs each);
   - drops file IDs whose step bit is already set (idempotent);
   - runs the **global sha256 dedup** (copy by reference when the hash has been done);
   - calls the same step function the CLI uses;
   - sets `file.steps_done` bits and writes the outbox in the same commit;
   - deletes the messages.
5. **Failures:**
   - A failed message reappears after the visibility timeout. After 3 receives it moves to the shared DLQ.
   - Per-file errors become an `enrichment` row (FAILED/SKIPPED only).
   - `cipher redrive <step>` replays the DLQ after a fix.
6. **Progress:** counters on a standing `enrichment_run` row per dataset × step. The existing UI and `cipher estimate` keep working, and nothing scans billions of rows.
7. **Freshness:** `extract-text` reads the raw file from `landing/` (kreuzberg, pyparse), writes the full text to `derived/text/<sha256>.zst`, cuts it into chunks (cheap CPU) and stores the thin chunk rows (offsets only) in Postgres. `index-text` then writes a JSON file doc (name, path, type, dates, email headers) and one JSON chunk doc per chunk (text, no vector yet) to ES, so the file is keyword-searchable in minutes. `embed-text` later reads the text back from S3 (one GET per file, sliced by the chunk offsets; S3 + Postgres stay the source ES can be rebuilt from), calls clir and adds the vector to the existing chunk doc as a partial update. Mentions and faces land the same way.

**Wiring up a dataset** (the one manual step): `cipher create-dataset --source s3://bucket/prefix`. It does three things:
- saves the source on `dataset`;
- adds the S3 event notification for the prefix;
- starts an Inventory-driven backfill.

Steps that aren't per-file run **outside the queues**:

| Step | Mode |
|---|---|
| `resolve-entities` | continuous sweeper: every ~minute, per dataset, takes the name groups (`mention.normalized_value`) that gained unresolved mentions since its last pass (a watermark on the dataset's `enrichment_run` row, no new flag) and runs today's per-name unit on them. Measured on a 2,000-file `rag` sample (20 passes vs one run): same entity count (3,257 vs 3,260), but today's code re-scores every still-unresolved name each pass (7× the time, 1,496 s vs 202 s), so the sweeper must touch only names with new mentions; and passes doubled the review items (248 vs 123) while each covered fewer mentions. Review is therefore ranked and pulled by analysts, not cleared like an inbox |
| `cluster-faces`, `graph-analytics`, `profile-dataset`, `reconcile-search` | one scheduler CronJob every 15 min (`cipher run-due`) checks each dataset's change counters against the last run and starts whatever is due (e.g. graph: +5% edges or nightly with any change); "Run now" in the pipeline UI starts one by hand |
| `link-face-cooccurrence`, `extract-relationships`, `match-faces` | become per-file queue steps (run when that file's faces or mentions land) |

## 5. SQS queues

**Every analytic gets its own queue and its own Deployment**, so each scales, fails and reports progress on its own: 18 queues plus **one shared DLQ** (several source queues can point their redrive policy at the same DLQ, and a move task returns each message to its source queue), 19 in all.

Message shape: `{"datasetId", "step", "fileIds": [...≤100], "attempt"}`, sent with `MessageGroupId = datasetId`.

| Queue (`cipher-<step>`) | Today's step | Runs on | Filetype gate |
|---|---|---|---|
| `ingest` | staging (S3 events, Inventory lines) | CPU | all |
| `extract-archives` | archive_extraction | CPU, sandboxed (gVisor, no egress) | archive; members re-enter `ingest` |
| `extract-text` | text_extraction | CPU | document, email |
| `index-text` | (new: keyword index into ES) | CPU | has text |
| `ocr` | ocr (Indra) | CPU | scanned pages, images behind the CLIP gate |
| `embed-text` | text_embedding | GPU service (clir) | has text |
| `detect-language` | language_detection | CPU | has chunks |
| `extract-selectors` | selector_extraction | CPU | has text |
| `extract-entities` | entity_extraction | GPU service (nerd, gliner) | has text |
| `extract-relationships` | relationship_extraction | CPU | entities + selectors done |
| `extract-events` | event_extraction (gate → Gemma 4) | GPU (vLLM) | email, .ics |
| `extract-signatures` | signature_extraction (gate → LLM) | GPU (vLLM) | email |
| `extract-tables` | table_extraction | CPU | table |
| `extract-contacts` | contact_extraction | CPU | contact |
| `embed-images` | image_embedding | GPU service (setfitcv) | image |
| `extract-locations` | exif_location | CPU | image |
| `detect-faces` | face_detection | GPU service (face) | image |
| `match-faces` | face_matching (+ face co-occurrence) | CPU | faces |

**Priority without lanes: SQS fair queues.** Every message carries its dataset as `MessageGroupId`, and SQS serves quiet groups ahead of one flooding the queue, so a 100M-file backfill can't starve a new dataset. No consumer changes are needed. CloudWatch adds `…InQuietGroups` metrics. Add a high-priority queue later only if fairness proves not to be enough. See [SQS fair queues](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-fair-queues.html).

**User requests skip the queues.** Summaries, translation, custom prompts and jina OCR of a single page are called by the API directly on the model service, and the result is written back to the datastore when it finishes.

**Cost:** ~50k–500k messages/day × ~3 API calls is under $1/day.

## 6. How many things are managed

| Kind | Count | What |
|---|---|---|
| Analytics libraries | 15 | clir, face, filetyper, pyxberg, pyparse, setfitcv, pyocr, pyvllm, pyprompt, pygliner, nerd, pyarchive, pytabular, pyselectors, pygraph |
| Pipeline steps today | 24 | 19 `EnrichmentType`s + staging + 4 follow-ups (resolution, face co-occurrence, profile, graph analytics) |
| Queue workers (Deployments) | 18 | one per queue in §5, plus the outbox relay |
| GPU model services | 6 | clir, nerd, gliner, setfitcv, face (L4, packed 2–3 per GPU); vLLM `translate` = Gemma 4 E4B for events, email signatures + translation (L4); jina `ocr` only on demand; chat uses an enterprise LLM service |
| Sweepers / CronJobs | 2 | resolution sweeper; one scheduler that runs cluster-faces, graph-analytics, profile-dataset, reconcile-search when due |
| Front door | 3 | API, frontend, migrate Job |
| Container images | one per analytic + 5 | `cipher-<step>` for every queue worker (one Dockerfile, `--build-arg EXTRA=<uv extra>`, shared base layer), plus `cipher-api`, `cipher-frontend`, `cipher-sandbox`, `cipher-models`, `cipher-vllm` |
| Stateful | 3 (+1) | RDS Postgres + replica, ECK Elasticsearch, S3 (+ optional Neo4j) |

All of it is about **29 Kubernetes workloads**, one image per queue worker plus 5 shared images. The images are built from the uv extras that already exist in `pipelines/cipher-orchestration/pyproject.toml`; each pod bakes its extra instead of `ensure_stage_env` at runtime.

## 7. Resources

Keeping up with 300k files a day takes **2 CPU machines and 3 GPUs**. Chat and the agent call an enterprise LLM service (the existing `LLM__*` provider settings), so they need no GPU here; the pipeline's own LLM work (events, email signatures) stays on Gemma 4. A 100M-file backfill over two weeks adds **~20 CPU machines and 3 GPUs** for those two weeks only. Both assume 70% documents / 30% emails, and documents costing 8× an email to extract (*assumed*, from the text-length ratio).

### Machines

| Machine | For 300k files/day | Extra for a 100M-file backfill |
|---|---|---|
| CPU, 16 vCPU (c7i.4xlarge, Spot) | 2 | +20 |
| GPU L4 (g6.xlarge): embeddings, entities, images, faces | 2 | +3 if embedding tuning works, +28 at today's speed |
| GPU L4: Gemma 4 for events (+ translation) | 1 | none (backfill events run on demand) |
| Postgres (RDS r7g.4xlarge) + read replica | 1 + 1 | none |
| Elasticsearch data nodes, 64 GB, NVMe (+ 3 masters) | 6 per 100M files stored | none |

Every analytic runs at the same time; they don't take turns. Each is a container, and a machine runs many containers side by side, each with a fixed CPU/memory slice. Most analytics need a fraction of one CPU.

### Static layout (start here, no autoscaling)

Every container runs all the time at a fixed size on fixed machines. This handles 300k files a day; nothing scales to zero.

| Machine | Containers on it (slice of the machine) |
|---|---|
| CPU 1 (16 vCPU) | text extraction ×2 (4 vCPU each), Indra OCR (4), stager (1), keyword index (1), outbox relay (0.5), language detection (0.5), spare (1) |
| CPU 2 (16 vCPU) | selectors ×2 (1 each), archive extraction (2), entity resolution (2), relationships, tables, contacts, locations, face matching (0.5 each), the six GPU callers (0.5 each), scheduled jobs (4) |
| GPU 1 (L4) | text models together: clir, nerd, GLiNER |
| GPU 2 (L4) | setfitcv, faces, and a second copy of clir |
| GPU 3 (L4) | Gemma 4: events and translation |

A GPU analytic is two pieces: a small CPU container that reads its queue and sends batches, and the model loaded on a GPU machine. Several models fit on one GPU and serve requests as they arrive.

### Backfills

A backfill of 100M files in two weeks is 83 files/s, ~24× the daily rate (3.5 files/s), so it needs ~24× the machines for those two weeks: 2 CPU machines become ~22 ("+20").

GPUs depend on text embedding. At today's measured 41 chunks/s per GPU the backfill needs ~28 extra GPUs. That speed is limited by the code around the model; fixing it should make embedding ~10× faster, and then 3 extra GPUs are enough ("+3 vs +28").

On the static layout, a 100M-file backfill takes months alongside daily inflow. To go faster, either:
1. **by hand:** add machines and raise each worker's replica count for the backfill, then lower them; or
2. **with KEDA (later):** workers add replicas as their queue grows and remove them as it empties; machines follow, and GPU machines drop to zero between backfills.

### Per analytic

Speeds were measured on the dev box (20 vCPU, 2× RTX 3090) from `enrichment_run`. Each row turns that speed into what one day of inflow, or the backfill, needs.

| Analytic | Runs on | Measured speed | For 300k files/day | For 100M in 2 weeks |
|---|---|---|---|---|
| Text extraction | CPU | 2.5 emails/s per vCPU; documents assumed 8× slower | 9 vCPU | 200 vCPU |
| OCR (Indra) | CPU | 0.7 pages/s per vCPU; 10% of docs scanned × 10 pages (*assumed*) | 4 vCPU | 85 vCPU |
| Selectors | CPU | 18 emails/s per worker (database writes) | 2 workers | 28 workers |
| Staging, keyword index, language, relationships, tables, contacts, locations | CPU | 250+ files/s each, or small volumes | 1 worker each | 1–4 workers each |
| Archive extraction | CPU, sandboxed | not measured | 1 worker | up to 20 workers |
| Entity resolution | CPU | 14 name keys/s (0.46 keys per file) | 1 worker | 3 workers |
| Text embedding | GPU | 41 chunks/s per GPU (13 chunks per file) | 1.2 GPUs | 27 GPUs today, ~3 after tuning |
| Entities (NER) | GPU | 76k tokens/s per GPU | shares a GPU | 3 GPUs |
| Image embedding, faces | GPU | 54 and 17 images/s per GPU | shares a GPU | 1 GPU |
| Events | GPU | Qwen: 0.51 files/s, 33% of emails pass the gate; Gemma not yet measured | 1 L4 | on demand |
| Email signatures | GPU | 29 files/s | shares the events GPU | shares it |
| jina OCR (on demand only) | GPU | 5 files/s per GPU | — | ~12 L4 if it replaced Indra |

Text embedding is the row to fix first: 41 chunks/s is held back by the pipeline around the model, not the GPU. Batching through the model service (~4×) and ~2,000-character chunks (2.5× fewer) should bring the backfill from 27 GPUs to about 3.

Storage per 100M files: S3 ~0.3 TB of text plus the source data.

**Two findings to fix before scale** (both measured, not assumed):
1. **Event LLM:** a 33% gate pass rate at 0.51 files/s (Qwen3.8-27B, which produced every LLM event on the dev DB) would take ~230 GPU-days per 100M files.
   - Agreed direction: point the events pack at Gemma 4 E4B after a quality check on a sample.
   - A stricter gate waits until enough events are annotated.
   - Only 764 of the 8,347 LLM files (9%) produced an event: 907 LLM events, plus 34 from `.ics` at no cost.
   - Options:
     - Train a stricter gate on those 8,347 recorded outcomes.
     - Route gated files to Gemma 4 E4B, which is already on pyvllm.
     - Run events on demand for backfills.
     - Drop LLM events.
2. **graph_analytics** is superlinear: 4.6k nodes took 9 s (~500 nodes/s), while 76k nodes took 2.4 h (8.7 nodes/s).
   - Suspected cause: the copied-together layer, where pairs grow with recipients², up to 50 per email. Not profiled yet.
   - Options, in order:
     - Profile first.
     - Fix it in place, or move to Neo4j GDS.
     - Recompute only the communities that changed.

## 8. Containers and workloads

**Images: one per analytic, from one Dockerfile.** Every image is a shared base layer (Python, orchestration, datastores, schemas: ~190 MB after trimming) plus one layer with that analytic's uv extra. The workspace has a single `uv.lock`, so every image carries the same versions; all are built from the same commit and deployed together because they share the database schema. A node running 12 analytics stores the base once, so disk is about the same as one shared image, but each pod pulls only its own layer and CI rebuilds only the small top layers.

Measured dependency size per extra on top of the base (installed, from `uv.lock`, 2026-12-07):

| Analytic | Own deps | Biggest piece |
|---|---|---|
| selectors, contacts, events, relationships, the GPU callers | ~0–100 MB | — |
| staging | ~100 MB | magika + onnxruntime |
| text extraction | ~180 MB (7.9 GB today) | kreuzberg, PDF libs; today `kreuzberg[easyocr]` adds torch + 5.3 GB CUDA |
| graph analytics | ~170 MB | scipy, scikit-learn, igraph |
| language detection | ~150 MB | fastText lid.176 model (131 MB) |
| tables | ~370 MB | polars + pyarrow |
| OCR (Indra) | ~2–2.8 GB (8 GB today) | CPU torch |

**Environment changes this needs (slice 1):**
1. EasyOCR becomes an optional extra in `pyxberg`; extract-text sends scanned pages to the `ocr` queue instead of OCRing them itself.
2. Base trims: pymorphy3 dictionaries (31 MB, via cipher-places) move to the resolution/places extra, `openai` (via pyprompt) to the LLM steps' extra, and one Postgres driver instead of both psycopg2-binary and asyncpg if Alembic allows.
3. GPU callers use HTTP clients only and never import clir, setfitcv or GLiNER.
4. The OCR image installs torch from the CPU-only index.

Further savings to measure first: dropping pyarrow from tables.


| Workload | Kind | Image / command | Node group | Scales on | Start size |
|---|---|---|---|---|---|
| api | Deployment + HPA + PDB | `cipher-api` / `cipher-serve` | api | CPU, 3–10 | 4 vCPU / 12 GB |
| frontend | Deployment | `cipher-frontend` | api | 2–4 | 1 vCPU / 1 GB |
| stager | Deployment + KEDA | `cipher-ingest` / `cipher consume ingest` | cpu-workers (Spot) | `cipher-ingest` depth, 1–40 | 2 vCPU / 4 GB |
| extract-archives | Deployment + KEDA | `cipher-sandbox` / `cipher consume extract-archives` | sandbox (gVisor, egress-denied) | queue depth, 0–20 | 2 vCPU / 8 GB + 100 GB ephemeral |
| one worker per CPU analytic (extract-text, index-text, ocr, extract-selectors, detect-language, extract-relationships, extract-tables, extract-contacts, extract-locations, match-faces) | Deployment + KEDA each | `cipher-<step>` / `cipher consume <step>` | cpu-workers (Spot) | its own queue depth + age | extract-text and ocr 4 vCPU / 8 GB, others 1–2 vCPU / 2–4 GB |
| one worker per GPU analytic (embed-text, extract-entities, embed-images, detect-faces, extract-events, extract-signatures) | Deployment + KEDA each | `cipher-<step>` / `cipher consume <step>`, calling the model service | cpu-workers | its own queue depth | 1 vCPU / 2 GB |
| models-text | Deployment + Service | `cipher-models` / `clir-api` + `nerd-api` + `pygliner-api` | gpu (g6.xlarge L4) | in-flight requests, 0–8 | 1 GPU |
| models-vision | Deployment + Service | `cipher-models` / `setfitcv-api` + `face-api` | gpu (L4) | 0–4 | 1 GPU |
| vllm-translate (Gemma 4 E4B: events + translation) / vllm-ocr (jina, on demand) | Deployment + Service | `cipher-vllm` | gpu (L4) | in-flight, 0–4 / 0–2 | 1 GPU |
| outbox-relay | Deployment (2, leader-elected) | `cipher consume relay` | cpu-workers (on-demand) | fixed | 0.5 vCPU |
| resolve-sweeper | Deployment | `cipher resolve-entities --follow` | cpu-workers | 1–4 | 2 vCPU / 4 GB |
| scheduler (graph-analytics, cluster-faces, profile-dataset, reconcile-search) | CronJob, every 15 min | `cipher run-due` | cpu-workers | schedule | 4–8 vCPU / 16 GB |
| migrate | Job (Helm pre-upgrade) | `alembic upgrade head` | system | per deploy | — |
| elasticsearch | ECK CR | 3 masters + N data | search (i4i / r7gd) | manual + ILM | 64 GB RAM, NVMe |

**Outside the cluster:** RDS, S3 (`landing`, `derived`, `models`), SQS, ECR, Secrets Manager (External Secrets), Managed Prometheus/Grafana. Infra as code lives in a new top-level `deploy/` (Terraform + Helm + Dockerfiles).

## 9. Near-zero downtime
- Rolling/blue-green Deployments with PDBs.
- Expand → backfill → contract migrations, run as a pre-deploy Job.
- ES changes go to a new stamped index, then the alias swaps (already the pattern).
- Consumers stop receiving on SIGTERM and finish their batch. SQS visibility timeouts replace `reset_stuck_enrichments`.
- Dashboards per step: queue depth, oldest-message age, DLQ count, GPU utilisation, freshness SLO.
  - **Freshness SLO:** p95 arrival → keyword-searchable < 10 min; → fully enriched < 2 h.

## 10. Build order
1. **Containers + infra:** per-analytic images plus the environment changes in §8, Terraform, Helm, ECK, model weights in S3. Deploy the **static layout** (§7): fixed replicas, no KEDA. Run today's `cipher worker` on EKS as a smoke test.
2. **Streaming core** (KEDA autoscaling comes after this works on the static layout):
   - `cipher consume`, the outbox + relay, step bitmasks, and a slim `enrichment` table;
   - the stager with S3 events + Inventory;
   - global sha256 dedup and fair-queue group ids.
   - Order: extract-text → index-text first, then embed, selectors, NER.
3. **Storage move:** text → S3, ES as the chunk primary, thin `chunk`, partitioning (`cipher partition-migrate`), read replica.
4. **GPU services + incremental knowledge:** model services with batching, OCR overflow to Indra (CPU), the resolution sweeper, the scheduler, the event-LLM gate fix, graph analytics made incremental.
5. **Scale proof:** benchmarks at 3M → 30M files on a document-heavy mix, a sustained-inflow test at 10 files/s with 10× bursts. Then re-measure §2 and §7 and apply the mentions gate.
