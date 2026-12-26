# The pipeline

How a dataset goes from files to enriched data: the stages, the dependency graph, time estimates, and
the run plans and workers that execute it on several hosts. The command-by-command order is
[running-analytics.md](running-analytics.md); every command is in [cli.md](cli.md).

**In one line:** staging fixes the file inventory; each **enrichment** is a re-runnable `cipher`
command with a per-file queue in Postgres; an admin queues steps from the dataset page and a
`cipher worker` on each host runs them. Postgres is the queue.

---

## 1. Stages

| Stage | Commands | Writes | Milestone |
|---|---|---|---|
| **Stage** | `create-dataset`, `load-files <uri>` | `file` rows (type, group, hashes, uri) | `dataset.date_staged` |
| **Enrich** | `extract-archives`, `extract-text`, `ocr`, `embed-*`, `detect-faces`, `extract-*`, … | per-file `enrichment` rows + domain rows | per-enrichment progress |
| **Resolve** | `resolve-entities` (one call) | `mention.entity_id`, auto-created entities, suggestions | Verify and Resolve tabs |
| **Follow-ups** | `link-face-cooccurrence`, `graph-analytics`, `profile-dataset`, `sync-search` | derived data | — |

Staging is cheap and deterministic and produces the inventory every estimate is computed against.
`load-files` crawls a directory or `s3://bucket/prefix/` with include/exclude globs and copies nothing:
each `file.uri` says where the file already is. Re-running it skips files already staged.

Resolution is not an enrichment: it is a sweep over every file's mentions at once, so it has no
per-file queue or estimate. It reports its own steps instead.

**Each input is processed once, wherever it turns up.** Steps are keyed on what they read: the bytes
(`sha256`: images, faces, identity documents) or the text (`text_id`: chunks, embeddings, language, NER,
selectors, email signatures). A copy of something already processed, in the same or another dataset, only
links to the stored result and adds its dataset to the result's `dataset_ids`; a step's progress counts it
as done. What is really per copy is still done per copy: parsing an email's headers, where a file was
found, header mentions (sender, recipients). See [access-control.md](access-control.md) §2 and
[search.md](search.md).

**Every command is re-runnable.** Work is tracked per file in `enrichment` (or deduped on a natural key),
so a re-run picks up what is still pending. A crashed run's claims go back to the queue once its
heartbeat is stale (2 min). Undo a step with its `reset-*` command or `retry-failed`.

## 2. Dependency graph

`ENRICHMENT_DEPENDENCIES` (`cipher/schemas/ingestion/enrichment.py`, also at `GET /enrichments/config`)
is the single source of truth. Hard prerequisites only:

```
archive_extraction ─┬─▶ text_extraction ─┬─▶ ocr (PDF pages)
                    │                    ├─▶ text_embedding
                    │                    ├─▶ selector_extraction ─┐
                    │                    ├─▶ entity_extraction ───┴─▶ relationship_extraction
                    │                    ├─▶ signature_extraction
                    │                    └─▶ image_extraction ┄┄▶ image_embedding, face_detection, plate_detection
                    ├─▶ image_embedding, exif_location, contact_extraction, table_extraction
                    ├─▶ plate_detection
                    └─▶ face_detection ──▶ face_matching, face_clustering
```

`┄┄▶` is **runs after** (`ENRICHMENT_RUNS_AFTER`): when both are planned the right side waits, but
choosing it never adds the left side (`GET /enrichments/config` returns it as `runsAfter`).

- `image_extraction` creates the images inside documents. Image search, faces and plates run after it when
  it is planned too, so they cover those images, but don't require it. It waits for `text_extraction` only because that saves
  the documents emails attach (it reads no text, so a text correction never redoes it: `FILE_PRODUCERS`).
- `archive_extraction` comes first because it creates the files inside archives; `extract-text` runs it
  for you and loops emails ↔ archives until nothing new turns up (a zip can hold an email that attaches
  another zip).
- Text analytics take `filetype_groups` (defaults in `DEFAULT_FILETYPE_GROUPS`; `table` is off
  everywhere because the column mapping covers it). `image` and `table` files are only queued once they
  have text (images get text from OCR, which a CLIP "has text" gate decides). A document or email whose
  text extraction failed (e.g. a truncated PDF) is not queued for the text analytics: the failure is
  counted once, under `text_extraction`, and a later run queues the file if it gets text after all
  (`queue_text_readers`).
- `text_summarization` is opt-in (one LLM call per file); `table_extraction` only emits files whose
  table mapping is verified.
- `code` and `text` files (plain text, markdown, rtf, config) get no text by default
  (`extract-text --filetype-group code` / `text` opts in, or one filetype: `--filetype markdown`): what they
  hold varies too much, from prose to logs and dumps. Every text step takes the same filetype selection
  ([cli.md](cli.md)); it narrows both queueing and claiming of that step's work (`filetype_scope`). `text_summarization` reads what it needs without storing it -- a code file's source, an image's pixels (resized, sent to the
  vision model with any OCR text) -- and keeps only the summary chunk. A file without text has its summary
  on its bytes (`chunk.sha256`); search groups by the **content key** `coalesce(text_id, sha256)`. When OCR
  later gives the file a text, its summary moves onto that text.

`enrichment_prerequisites(t)` returns the transitive set. The request wizard and the pipeline view use it
to switch prerequisites and dependents on and off together.

## 3. Estimates

Every command is wrapped in `record_run` (`orchestration/run_recorder.py`), which writes an
`enrichment_run` row: type, dataset, device, unit (`image`, `file`, `page`, `llm_file`, …), unit count,
params, duration, status, progress. `device` must be what `run_device()` (`schemas/ingestion/estimation.py`)
expects, or the estimator ignores the run: the `--device` value for embedding, face and plate detection,
`cuda` for OCR (`cpu` with Indra), and `na` for every other step, LLM steps included. From those rows:

```
estimate = startup + remaining_units × median(seconds per unit)   (low/high from p25/p75)
```

- **Startup** is the median time from claiming a plan step until its work begins (loading models), kept apart
  so a short run doesn't make every file look slow. Only steps run by a worker record it.
- **Text size** replaces units for `TEXT_SIZED_STEPS` (embedding, selectors, NER, language) once some text is
  extracted: they take as long as the text is, not as many files as hold it.
- **OCR** is timed by the page: the scanned pages text extraction recorded (`image_pages`), plus one per image. It has
  no time until text extraction has read every PDF.
- **Ranges:** where it isn't known yet how much needs work (images that may hold text or an ID, text OCR will add),
  the low end counts only what is sure to, the high end all of it. Nothing assumes a typical share.
- **This computer's** runs are used when it has any (`enrichment_run.computer`, its hardware); otherwise other
  computers' runs, and the estimate says so.

`cipher check-computer` gives a new computer its first rates: it runs the steps over the sample files
(`SAMPLE_FILES_DIR`, the same on every computer; written on first use, and any files may be added) as a plan, then
deletes the dataset and keeps the timings. Steps whose model isn't set up are left out.

Rates are per `(enrichment_type, device)` and measured from the first run;
**nothing is guessed**. An analytic with no history says "no run history yet", and totals say
"+ N not yet timed". Estimates cover only the remaining share. Pure functions in
`cipher/schemas/ingestion/estimation.py`.

Surfaces: the pipeline card on `/datasets/{id}` (`GET /datasets/{id}/enrichment-estimates?device=`),
`cipher estimate`, `cipher rates`. The request wizard shows none: it fires before any files exist.

---

## 4. Run plans and workers

```
 web + API host ──insert──▶ Postgres (enrichment_run = steps, enrichment = files) ◀──claim / heartbeat──┐
 (pipeline view)                                                                                       │
                       CPU hosts: cipher worker --pool cpu  ──HTTP──▶ LLM service (own GPU machine)    │
                       GPU host:  cipher worker --pool gpu  (embeddings, faces, NER, OCR) ─────────────┘
                       all hosts read files from local disk or S3
```

**Requests** are GitHub issues filed from the request wizard. **Running** is an admin's job: from the
dataset page's enrichment pipeline (*Run selected*, or a row's `⋯` menu: Stage files…, Run now, Run
again, Stop). Each step is an `enrichment_run` row with `status = queued`, a `plan_id`, `depends_on`
(step types in the same plan), `pool` and `services`.

**Pools and services.** A *pool* is the kind of host a step needs: `cpu` or `gpu`. The LLM is not a pool
but a **service**: an OpenAI-compatible endpoint that CPU steps call over HTTP, capped per service
(default one step at a time). `step_requirements` derives pool and services from the step's parameters
(`--extractor gliner` → gpu, `--extractor llm` → cpu + llm). `ocr` is cpu.

**One GPU for everything** (`LLM_SHARES_GPU=true`, for the workers and the API; off by default). The local LLM
fills most of a GPU, so on a machine with only one, a gpu step and a step calling the LLM never overlap
(`claim_next`), and each step starts or stops pyvllm's `llm` first (`shared_gpu.make_room`). LLM steps wait while a
gpu step is ready, so the LLM loads once rather than once per switch. Chat gets an on/off
switch: the assistant is off while any step runs, and an admin turns it on afterwards. Point translation at the
same model (`PACK_LLMS__TRANSLATE__*`, see [`assets/bootable/cipher.env`](../../assets/bootable/cipher.env)).

**The worker** (`cipher worker --pool cpu|gpu`, `orchestration/worker.py`):

1. claims, under one advisory lock, the oldest queued step for its pool whose dependencies are done,
   whose services are under their cap, and that isn't a whole-dataset step already running on that
   dataset; on the gpu pool it also needs a free GPU slot;
2. runs the `cipher` command as a subprocess (`CIPHER_RUN_ID` makes `record_run` adopt the row) with a
   log file per step;
3. heartbeats every 30 s; a step being cancelled gets SIGINT, then SIGTERM, then SIGKILL (2 min apart);
4. when nothing is queued, **joins** a running per-file step that still has pending files (up to
   `--max-hosts-per-step`); the per-file queue splits the work.

Whole-dataset steps (`match-faces`, `cluster-faces`, `resolve-entities`, `profile-dataset`,
`graph-analytics`) never split. Each run row records the branch, commit and `uv.lock` hash it ran on, and
the UI warns when that differs from the one it was queued on (`--strict-version` refuses instead).

**Where is it running?** Each step's row records host, worker pid, step pid and log file
(`--log-dir`, default `~/data/cipher/worker-logs/<run id>.log`). The row's **Details** shows copyable
`tail -f <log>` / `ps -g <pid>`; `cipher runs [--here]` lists queued and running steps from any machine.

**Stage environments.** A host installs only the uv extras a step needs, from `uv.lock`, the first time
it runs it (`ensure_stage_env`): the first `detect-faces` installs `face`, the first `embed-text`
installs `clir`. `CIPHER_STAGE_ENV_ISOLATED=1` uses a throwaway env per call; `CIPHER_AUTO_ENV=0` uses
whatever env is active.

### Guided start

With `DRIVES_DIR` set, admins get a **Process files** page (`/start`): run the system check, pick a folder, choose
analytics, go. Picking a folder also unpacks its archives and extracts its text (`FINDING_STEPS`), so the times shown next are
counted from the real files. It is off by default, and can browse nothing outside that folder. It creates an ordinary dataset and
run plans, so the dataset's processing page shows and controls the same steps.

## 5. Files: local or S3

Every location is a **uri**: a directory or `s3://bucket/prefix`. `cipher.utils.uri.Uri`
(`universal_pathlib`) reads both with the same code; S3 credentials come from boto3's standard chain
(`cipher-utils[aws]`).

- **Reading** never writes to the source. A local file is read from its path; an S3 file as bytes or a
  seekable stream (zip and tar read only the byte ranges they need, even a 50 GB archive). Only `7zz` and
  path-only readers get a temp copy. Bytes over `MAX_IN_MEMORY_MIB` stream to a temp file.
- **Writing:** files Cipher creates (archive members, decoded `.gz` files, email attachments) go to the
  **output store**, `<output uri>/<sha256[:2]>/<sha256[2:4]>/<sha256>`, written once however often the
  content appears. The output uri defaults to `<OUTPUT_URI>/<dataset id>/`; steps that write take
  `--output-uri`. A file's `path` says where it was *found*; its `uri` says where its bytes are.

### Files found inside other files

Archive members and email attachments become ordinary `file` rows (archive engines, sandbox and limits:
[`analytics/pyarchive`](../analytics/pyarchive/README.md)):

| Field | A member |
|---|---|
| `path` | where it was found, for display only: `/data/x.zip/docs/a.pdf` |
| `uri` | its bytes in the output store (many rows may share it) |
| `parent_id` | the exact archive or email it was found in |

Every sighting is its own row (unique on `(dataset_id, path)`), so the same attachment in two emails is
recorded twice and stored once. The file tree builds folders from `path`, so an unpacked archive opens
like a folder. Member names are cleaned for display (no `..`, drive letters or leading `/`; duplicates
get `~2`); nothing is ever written under a member's own name.

**Compression is an encoding, not a file.** `report.csv.gz` is a csv; `logs.tar.gz` is a tar. Staging
types through one compression layer and records `file.compression` (`gzip` / `bzip2` / `xz` / `zstd` /
`lz4` plus the as-found hashes and size). A compressed container is one row whose members point straight
at it; a compressed single file is decoded into the output store and the **same row** takes the decoded
uri and hashes, so it dedups against an uncompressed copy.

**Encryption.** `file.is_encrypted` means *reading this file needs a password* (a PDF locked only
against editing isn't encrypted); analytics skip such files (`encrypted: needs a password to read`).
Archive passwords: `ARCHIVE_PASSWORDS_FILE`. S/MIME and PGP emails are flagged; their headers are still
read and the encrypted body becomes a flagged `smime.p7m` child. Microsoft IRM mail is not detected.

## 6. Changing data after a run

| Situation | What to do |
|---|---|
| OCR got the text wrong | **Correct the text** (admin, from the file's text view; `PUT /files/{id}/text`). The correction applies to the shared text, so to every copy holding it, in every dataset. Mentions on untouched text keep their place at new offsets, a mention whose words changed takes the new spelling (losing its entity link if its name key changes), and one whose words are gone is deleted. A dry run lists all of that and the steps that already read the old text; saving from the app redoes every one of them: search chunks are rebuilt and re-embedded at once, the others (selector, entity and event extraction, summary, language detection, translation) are put back to pending for the next pipeline run, extraction adding mentions only where the text changed and analyst work kept. The API still takes `rerun` (the steps to redo; none if left out). Identity document reading isn't redone: it reads the image, not the text. The text is flagged `is_content_corrected`, so no pipeline re-run overwrites it. Refused while a step that reads the text is running on those files. |
| A file was typed wrong | admin `PATCH /files/{id}/filetype` with the right registry name; every copy is corrected and the next run of each step re-queues the file if it now fits. |
| Normalization code changed | `cipher rekey` ([cli.md](cli.md#after-changing-normalization-code-rekey)) |
| Anything else | the "Redo" table in [running-analytics.md](running-analytics.md#redo-and-maintenance) |

## 7. Adding an enrichment

1. Add the `EnrichmentType` member and its prerequisites in `schemas/ingestion/enrichment.py`.
2. In `estimation.py`, add it to `_UNIT`, `_ELIGIBLE_GROUPS` (leave it out to mark it not estimable)
   and `ESTIMATE_ORDER`.
3. Write the workflow in `cipher-orchestration`, wrap its CLI command in `record_run(...)` with the right
   unit, and add a stage extra if it needs heavy packages.
4. Add its parameters to `ANALYTIC_PARAM_MODELS` / `ANALYTIC_COMMANDS` (`schemas/ingestion/dataset_request.py`)
   and `features/datasets/request-types.ts`. `test_request_params.py` holds the form's parameters to the
   CLI's options and defaults; `test_run_plan.py` holds every step to a real command.
5. Add it to [cli.md](cli.md) and [running-analytics.md](running-analytics.md).

## 8. Not built

Two steps sharing one GPU, an offline wheelhouse script, read replicas for progress polling, and a run
against a real S3 bucket (only tested locally).
