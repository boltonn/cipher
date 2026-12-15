# cipher-orchestration

The `cipher` CLI and the pipeline behind it: every step that turns staged files into enriched data
(loading, extraction, embedding, NER, resolution, …), the run recorder that times each run, and
`cipher worker`, which runs queued steps on CPU and GPU hosts.

```bash
uv run --package cipher-orchestration cipher --help
```

Settings come from `backend/.env` (run commands from `backend/`). Each command installs the extras it needs
on first use (`environments.py`).

| Read | For |
|---|---|
| [docs/running-analytics.md](../../docs/running-analytics.md) | which commands to run, in what order |
| [docs/pipeline.md](../../docs/pipeline.md) | stages, dependencies, estimates, workers, adding an enrichment |
| [docs/cli.md](../../docs/cli.md) | every command |

Layout: `cli.py` (commands), one module per workflow (`extract_entities.py`,
`resolve_entities.py`, …), `run_recorder.py` (`enrichment_run` rows), `worker.py` (run plans),
`environments.py` (per-step uv extras).
