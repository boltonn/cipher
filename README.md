# Cipher

Cipher takes an unknown pile of data (mailboxes, drive images, document shares, spreadsheets, photos) and
triages it into a searchable knowledge graph: who is in it, how they connect, what happened when, and
where the evidence is. AI/ML does the first pass; analysts review and correct it in the same app.

## Key features

**An ontology at the centre.** Everything found in the data maps onto one typed model: people,
organizations, locations, groups and selectors (phones, emails, IBANs, handles, …), joined by typed,
directed relationships. Every fact is a **mention** anchored to the span of the file that states it, so
any claim can be traced back to its evidence. → [ontology](backend/docs/ontology.md),
[entities](backend/docs/entities.md)

**Fast analytic enrichment.** Independent analytics run over each file: file typing, archive unpacking,
email and document parsing, OCR, multilingual text and image embeddings, selector extraction, NER
(fine-tuned, zero-shot or LLM), faces, events, email signatures and table mapping. Each is per file,
re-runnable, and timed so the next run can be estimated. → [pipeline](backend/docs/pipeline.md)

**Entity resolution and annotation workflows.** An explainable resolver turns names into entities across
scripts and languages (transliteration, patronymics, nicknames), resolving automatically only on one safe
rule and suggesting the rest. Analysts verify, merge, resolve, relabel mentions in the text, tag images
and correct OCR; every decision is recorded and feeds the next run. AI/ML suggestions are always marked as
such. → [entity resolution](backend/docs/entity-resolution.md)

**A simple pipeline for limited resources.** Postgres is the only required store, and it is also the
queue. Each step is a plain `cipher` command that installs only what it needs, runs on one machine or
several (`cpu` and `gpu` worker pools, with the LLM as a shared service), works offline, and reads files
from disk or S3. Elasticsearch and Neo4j are optional read models for scale.
→ [runbook](backend/docs/running-analytics.md), [datastores](backend/docs/datastores.md)

**An extendable UI with viewers that match the workflow.** One search page across every kind of content,
viewers for emails and conversations, documents, tables, images, faces, maps, the calendar and the graph,
plus review queues where the decisions are made. Each feature is a self-contained frontend module over its
own API. → [viewers](backend/docs/viewers.md), [search](backend/docs/search.md),
[chat agent](backend/docs/chat-agent.md)

## Repository layout

```
backend/           Python workspace (uv)
  analytics/       independently deployable ML services (clir, setfitcv, face, nerd, pygliner, pyprompt, pyvllm, …)
  api/             FastAPI API (`cipher-serve`)
  libs/            shared packages: cipher-schemas, cipher-datastores, cipher-utils, cipher-names, cipher-places, cipher-orchestration (the `cipher` CLI and workers)
  scripts/         dev scripts (demo data, mbox splitting); benchmarks/ holds evals and timing runs
  docs/            how it works (start at backend/docs/README.md)
frontend/          Next.js app
assets/            offline install artifacts (Postgres extensions, model downloaders)
```

<details>
<summary><b>Setup</b></summary>

Requires [uv](https://docs.astral.sh/uv/), Python 3.12, Node 22.13+ with [pnpm](https://pnpm.io) (`corepack enable pnpm`;
on Node 25+ first `npm install -g corepack`) and Docker (or a
Postgres 18 you manage with the extensions in [assets/README.md](assets/README.md)).

```bash
# 1. Postgres 18 with pgvector, pg_search and PostGIS (the ParadeDB image has them all).
#    shm >= 1 GB, or HNSW index builds fail. shared_buffers big enough to hold the chunk search
#    indexes (the 128 MB default re-reads them on every search); ~1/8 of RAM. pg_prewarm reloads what was
#    in it after a restart (without it the first visit to a page can take over 10 s).
docker run -d --name cipher-postgres --shm-size=1g -p 5432:5432 \
  -e POSTGRES_USER=cipher -e POSTGRES_PASSWORD=cipher -e POSTGRES_DB=cipher paradedb/paradedb \
  -c shared_buffers=8GB -c shared_preload_libraries=pg_search,pg_cron,pg_prewarm

# 2. Python workspace
cd backend
cat > .env <<'ENV'
POSTGRES__HOST=localhost
POSTGRES__DATABASE=cipher
POSTGRES__USERNAME=cipher
POSTGRES__PASSWORD=cipher
MODEL_DIR=/path/to/models
ENV
uv sync --group dev --extra analytics-cpu --extra api   # with a GPU: --extra all-cuda instead of analytics-cpu
uv run --no-sync cipher create-tables --stamp-head
uv run --no-sync cipher download-models      # every model into MODEL_DIR, ~23 GB; --only for some

# 3. API on http://localhost:8000
uv run --no-sync cipher-serve

# 4. Frontend on http://localhost:3000
cd ../frontend && pnpm install && pnpm dev
```

In development, requests without an `X-User-Id` header run as the seeded **Dev Admin**.

Then load and enrich a dataset: [backend/docs/running-analytics.md](backend/docs/running-analytics.md),
which also lists the model weights and services (embeddings, faces, NER, OCR, the local LLM). For an
offline Postgres install on RHEL / Rocky, see [assets/README.md](assets/README.md).

</details>

<details>
<summary><b>Configuration</b></summary>

Settings are read from `backend/.env`. Nested groups use `__` (`POSTGRES__HOST`). Only Postgres is
required.

| Variable | Default | Meaning |
|---|---|---|
| `POSTGRES__HOST`, `__PORT`, `__DATABASE`, `__USERNAME`, `__PASSWORD` | port 5432 | the database (required) |
| `POSTGRES__POOL_SIZE`, `__MAX_OVERFLOW` | 10, 20 | connection pool, per process, so processes × (10 + 20) must stay under Postgres's `max_connections`; a request uses 1 connection, a search page up to 3; the laptop drive uses 5, 10 |
| `DATASTORE__BACKEND` | `postgres` | backend for every read repository |
| `DATASTORE__OVERRIDES` | `{}` | per-repository backend, e.g. `{"chunk_retrieval": "elasticsearch", "graph": "neo4j"}` |
| `ELASTICSEARCH__HOST`, `__PORT`, `__USERNAME`, `__PASSWORD`, `__CA_CERT` | port 9200 | only if a repository is on Elasticsearch |
| `NEO4J__URI`, `__USERNAME`, `__PASSWORD`, `__DATABASE` | `bolt://localhost:7687` | only if `graph` is on Neo4j |
| `RETRIEVAL__TEXT_RANKER` | `pg_search` | keyword ranker: `pg_search`, `pgroonga`, `bigm`, `core` |
| `RETRIEVAL__GRAPH_EXPAND_ENTITY_CAP` | 10000 | graph-expanded search fan-out limit |
| `SEARCH__LANE_BUDGET_MS`, `SEARCH__HISTORY_RETENTION_DAYS` | 1000, 14 | global search |
| `LLM__PROVIDER`, `LLM__MODEL`, `LLM__API_KEY`, `LLM__BASE_URL` | `openai`, `gpt-4o-mini` | chat and every LLM step. For pyvllm's local model: `local`, `Qwen/Qwen3.8-27B`, `$VLLM_API_KEY`, `http://localhost:8008/v1` |
| `PROMPT_REQUEST_TIMEOUT` | 180 | seconds per LLM request in pipeline steps |
| `MODEL_DIR` | — | the folder holding every model, each in its own subfolder (`cipher download-models` fills it); the model settings below override it |
| `TEXT_EMBEDDING_MODEL_DIR` / `_DEVICE` | in `MODEL_DIR` / `cpu` | Jina text embeddings (the API stays on CPU) |
| `IMAGE_EMBEDDING_MODEL_DIR` / `_DEVICE`, `IMAGE_HEADS_DIR`, `MIN_IMAGE_SIDE` | in `MODEL_DIR` / `cpu` | CLIP, image tag heads, smallest image side analysed |
| `FACE_MODEL_DIR` / `_DEVICE` | in `MODEL_DIR` / `cpu` | InsightFace |
| `NERD_MODEL_DIR` / `_DEVICE`, `GLINER_MODEL_DIR` / `_DEVICE` | in `MODEL_DIR` / `cpu` | NER models |
| `EASYOCR_MODEL_DIR` | — | fallback OCR only |
| `PYTABULAR_GLINER_URL`, `PYTABULAR_NERD_URL` | — | remote detectors for table mapping |
| `OUTPUT_URI` | `~/data/cipher/output` | where Cipher writes files it creates (directory or `s3://bucket/prefix`) |
| `ARCHIVE_PASSWORDS_FILE` | `~/data/cipher/archive-passwords.txt` | passwords to try on encrypted archives |
| `SEVENZIP_PATH`, `PYARCHIVE_MAX_ARCHIVE_GIB`, `MAX_IN_MEMORY_MIB` | — | 7-Zip binary, archive size cap, in-memory read cap |
| `CIPHER_GAZETTEER_PATH` | bundled `places.json.gz` | the offline place gazetteer |
| `LLM_SHARES_GPU` | off | one GPU for the pipeline and the local LLM: they take turns, and chat gets an on/off switch |
| `PYVLLM_MODEL_DIR`, `PYVLLM_LLM_GPU`, `PYVLLM_TRANSLATE_GPU`, `PYVLLM_GPU_MEMORY` | in `MODEL_DIR`, 1, 0, 0.9 | where pyvllm finds and runs its model |
| `CIPHER_AUTO_ENV`, `CIPHER_STAGE_ENV_ISOLATED` | on, off | per-step environments |
| `ACCESS_CACHE_SECONDS` | 30 | how long the API caches a user's memberships (0 disables) |
| `FILE_PRESIGN_SECONDS` | 0 | when > 0, file views of S3 files redirect to a presigned url of this lifetime (bucket CORS must allow `Range`); 0 streams through the API |
| `GITHUB__REPO`, `GITHUB__TOKEN`, `GITHUB__LABELS` | — | where dataset requests are filed as issues |
| `PERSON_REFERENCE_DIR` | — | reference face images |
| `LOG__LEVEL`, `LOG__TO_JSON`, `LOG__FILE`, `RELOAD`, `HOST`, `PORT` | `info`, off, —, on, `0.0.0.0`, 8000 | API server |
| `NEXT_PUBLIC_API_URL` (frontend `.env.local`) | `http://localhost:8000/api` | where the frontend calls the API |

`cipher datastores` and `GET /api/search/config` show what is actually running.

</details>

<details>
<summary><b>Development</b></summary>

```bash
cd backend
uv run --no-sync pytest           # all tests; one file: uv run --no-sync pytest api/tests/test_chat.py
uv run --no-sync ruff format . && uv run --no-sync ruff check .
uv run --no-sync ty check
cd ../frontend && pnpm exec tsc --noEmit && pnpm lint
```

**Migrations** (Alembic, in `backend/libs/cipher-datastores`) read `ALEMBIC_DATABASE_URL` or the
`POSTGRES__*` settings:

```bash
cd backend/libs/cipher-datastores
set -a; source ../../.env; set +a
uv run alembic upgrade head
uv run alembic revision -m "what changed"    # column or data changes need a revision
```

An empty database can skip the history: `cipher create-tables --stamp-head`. Each statement waits at most
`ALEMBIC_LOCK_TIMEOUT` (10 s) for a lock rather than blocking live queries.

**Postgres/Elasticsearch match test**: `api/tests/test_postgres_elasticsearch_match.py` checks both stores answer
alike; it runs with the other tests when Elasticsearch is reachable (slow: it copies Postgres into Elasticsearch
first) and skips otherwise.

**Conventions** (typing, Pydantic-first schemas, API casing, terminology, frontend patterns) are in
[CLAUDE.md](CLAUDE.md); the vocabulary is [backend/docs/glossary.md](backend/docs/glossary.md). Recipes:
adding an enrichment ([pipeline.md](backend/docs/pipeline.md) §7), extending the ontology
([entities.md](backend/docs/entities.md) §9), adding a `cipher` command ([cli.md](backend/docs/cli.md)).

</details>

#### Future Ideas

* organization hierarchy automatically
* communities including term analysis
* search can tell when its more of a chat question
* ip addresses of emails
* organization logos / images?
* chat with an individual file
* integration of external services / APIs (different knowledge bases of people, documents, travel, etc. sometimes with their own data models and that i have written python api client wrappers for with pydantic models)




