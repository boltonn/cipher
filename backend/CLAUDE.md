# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install (CPU-only)
uv sync --group dev --extra analytics-cpu --extra api

# Install (CUDA/GPU)
uv sync --group dev --extra all-cuda --extra api

# Run backend API (http://localhost:8000)
uv run --no-sync cipher-serve

# Download every model into MODEL_DIR
uv run --no-sync cipher download-models

# Run tests
uv run --no-sync pytest

# Format and lint
uvx ruff check --select I --fix && uvx ruff format

# Run image embedding service
uv run --package setfitcv --extra fastapi setfitcv-api
```

Run a single test file: `uvx pytest api/tests/test_chat.py`

Every `cipher` command is listed in `docs/cli.md` (pipeline order: `docs/running-analytics.md`). Add a
command only if it will be re-run (a pipeline step or a maintenance tool such as `cipher rekey`);
a one-time repair is a migration or a throwaway script. Update `docs/cli.md` when adding or removing one.

## Architecture

This is a UV workspace monorepo for a AI/ML based data triage platform.

### Workspace layout

```bash
analytics/     # ML analytics services (each independently deployable)
  clir/        # Multilingual text embedding (Jina model)
  face/        # Face Recognition using InsightFace
  filetyper/   # File type detection (Google Magika + heuristics)
  pykreuzberg/ # Rust-based text extraction & OCR
  pyparse/     # Email/document parsing (.eml, .msg, VCF, DOCX, PDF, etc.)
  setfitcv/    # Image embedding via CLIP
  pyocr/       # Page OCR: Indra OCR (CPU, in-process)
  pyvllm/      # Local models on one vLLM install (LLM and translation: Gemma 4 E4B)
api/           # FastAPI REST API (entry: cipher-serve)
scripts/       # dev scripts; benchmarks/ = evals and timing runs (analytic-specific scripts live in analytics/<name>/scripts)
libs/
  cipher-orchestration/ # Pipeline steps applying analytics to data into the datastores, the `cipher` CLI and workers
  cipher-datastores/    # DB layer: PostgreSQL (pgvector) + Elasticsearch
  cipher-schemas/       # Pydantic v2 models shared across all services
  cipher-utils/         # FastAPI, AWS, or other general utilities applicable to backend or multiple services
  cipher-names/         # Multilingual personal-name normalization and comparison for entity resolution
  cipher-places/        # Offline multilingual gazetteer for location resolution
```

### Shared packages

- **cipher-schemas** — source of truth for all Pydantic models (User, Dataset, File, Image, Message, Email, Enrichment, Job) and exception types (`EntityNotFoundError`, `EntityAlreadyExistsError`)
- **cipher-datastores** — `AsyncEngine`/`AsyncSession` setup, base repository classes with Postgres and Elasticsearch implementations
- **cipher-utils** — settings base class, FastAPI middleware (structured logging, CORS, exception handlers)

### Integration notes

When a feature is built (or changes shape), write or update `docs/integration/<feature>.md` in the
format in `docs/integration/README.md`: what to copy, what changed in existing files, migrations,
config, order and checks, so the feature can be ported into another copy of CIPHER that shares no git
history. A design that isn't built gets a short "design only" note.

### Terminology

`docs/glossary.md` is the canonical vocabulary — one term, one meaning across schemas, tables, API, CLI, frontend, and docs. Use those words exactly (e.g. `filetype_group`, not "content type"); backend `snake_case` ↔ frontend `camelCase` is the only permitted variation. Add a term there the first time it needs defending.
