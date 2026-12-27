# Filetype selection: integration notes

**Built** 2026-12-18. How it works: [cli.md](../cli.md) ("Which files a text step reads").

## What it adds
Every text step (`extract-text`, `embed-text`, `extract-selectors`, `extract-entities`, `summarize`,
`detect-language`, `translate`) can read whole filetype groups plus or minus single filetypes, e.g. extract
markdown without the whole `text` group, or skip `json` inside `document`. Conflicting choices fail before
the step starts. No data model change.

**Extended** 2026-12-26: the nine steps that can only read certain filetypes (OCR, the image steps, image and table
extraction) take `filetypes` / `exclude_filetypes` within `READABLE_FILES`; a run plan can be limited as a whole
(`enrichment_run.filetype_selection`, migration 0132); and what one step leaves out is left out by the steps that build
on it (`step_files` in `ingestion/run_plan.py`). `GET /enrichments/config` returns `defaultFiles`, so a form offers
only what an analytic reads.

## Requires in the target
`DEFAULT_FILETYPE_GROUPS` and per-group text steps; the enrichment repository's `get_pending_batch` /
`count_pending` / `queue_enrichments_by_filter` / `queue_text_readers`; request params that mirror CLI
options (`ANALYTIC_PARAM_MODELS`, `step_command`); the filetyper registry (`filetyper/data/registry.json`).

## Data model
None.

## Files
- schemas: `ingestion/enrichment.py` adds `FiletypeSelection` (`from_options`, `check(group_of)`,
  `groups_to_read`); `ingestion/dataset_request.py` adds `TextStepParams` (fields `filetypes`,
  `exclude_filetypes`, `selection()`), the base of the seven text steps' params; `ingestion/run_plan.py`
  `LIST_OPTIONS` maps list params to their singular repeatable flags.
- datastores: `postgres/repositories/enrichment.py` adds the `filetype_scope` ContextVar and `_in_scope`,
  ANDed into the four methods above for the scoped enrichment type only;
  `postgres/repositories/file.py` adds `filetype_group_map(dataset_id)`.
- orchestration: `cli.py` adds `ExcludeFiletypeGroupOption` / `FiletypeOption` / `ExcludeFiletypeOption`,
  `_filetype_selection` (options → selection, usage error on conflicts) and `_scope_filetypes` (checks
  against the dataset's files, sets the scope, returns the groups to loop); each text command calls both
  and records `selection.model_dump()` in its run params. Workflows are unchanged.
- API: new `services/filetype_selection.py` (`check_filetype_selections`: unknown names and no-op choices
  → 422 against the registry), called by `POST /datasets/requests`, `POST /datasets/requests/enrichments`
  and `POST /runs/plans`.
- frontend: `features/datasets/request-types.ts` (`filetypes` param kind, `FILETYPE_PARAMS` on each text
  step, `text` group option, zod `fileSelection`); `components/dataset-create-form.tsx` splits the
  comma list and shows the placeholder.
- tests: `cipher-schemas/tests/test_filetype_selection.py`, `api/tests/test_filetype_selection.py`,
  `test_run_plan.py::test_filetype_options_become_repeated_flags`, `test_request_params.py` mapping.

## Order
1. Schemas. 2. Datastores. 3. CLI. 4. API check. 5. Frontend. Each step leaves the old behaviour intact.

## Check it works
On a throwaway dataset with a pdf, a json and a markdown file:
`cipher extract-text --dataset-name <name> --no-archives --filetype markdown --exclude-filetype json`
extracts the pdf and the markdown only; `--filetype pdf` fails with "pdf is already read with the
document group".

## Gotchas
- Plain text has several filetypes (`txt`, `txtascii`, `txtutf8`, `txtutf16`); `--filetype txt` doesn't
  match a `txtutf8` file. Use the group, or name each.
- The scope narrows only the step's own enrichment type: other queues the step touches are unaffected.
- Work queued by an earlier run outside the new selection stays pending; it isn't claimed while the
  selection excludes it.
