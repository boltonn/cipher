# Scale architecture: integration notes

**Design only**, nothing built. The spec is
[proposals/scale-architecture.md](../proposals/scale-architecture.md); port that doc as is.

## What the design relies on in this codebase

If the target lacks one of these, the proposal's numbers or steps don't hold:

| Relies on | Where here |
|---|---|
| Measured step rates | `enrichment_run` table + `run_recorder.record_run`, `cipher rates` / `cipher estimate` (`schemas/ingestion/estimation.py`) |
| Per-step container images | uv extras per stage in `pipelines/cipher-orchestration/pyproject.toml` (`ensure_stage_env` today) |
| Read models on Elasticsearch | the datastore registry (`DATASTORE__*`), every repository implemented on ES |
| Access in every store | `dataset_ids` + Postgres row-level security (docs/access-control.md) |
| OCR on CPU | `pyocr` Indra engine (`cipher ocr --engine indra`) |
| Today's queue | `enrichment` table, `cipher worker`, `reset_stuck_enrichments` (replaced by SQS in the design) |
| Partitioning | [proposals/dataset-partitioning.md](../proposals/dataset-partitioning.md) |

## Order

The proposal's §10 build order applies. Re-measure §2 and §7 on the target's own data before sizing
hardware: the rates here are from one dev box and a mostly-email corpus.
