# Run findings, failure rule and adjustable estimates: integration notes

**Built** 2026-12-28. How it works: [pipeline.md](../pipeline.md) ("When a step fails", "What a step found", "Guided start").

## What it adds
A failed analytic no longer cancels the follow-up steps that only wait for it. Each finished step stores what it found,
shown beside it. The guided start's estimates count what analytics are expected to add for each other, with assumptions
the user can change, so every analytic gets a time. Its file filter takes single types.

## Where the default assumptions come from
Measured on 2026-12-29 on rag (34,510 files: 28,319 emails, what is attached to them, and archives), counted over
files as the estimates count them, and rounded:

| Assumption | Measured | Default |
|---|---|---|
| Emails with files in them | 1,291 of 28,319 (4.6%) | 5% |
| Files in each | 2,264 / 1,291 = 1.8 (62% images, 29% documents, 1% tables) | 2 |
| Documents with images | 304 of 682 (45%) | 45% |
| Images in each | 1,949 / 304 = 6.4 | 6 |
| Images that show text (score of 0.5 or more) | 2,318 of 3,417 (68%) | 68% |
| Images and PDFs that look like an identity document | 64 of 3,894 (1.6%) | 2% |
| Images that look like an emblem | 1,082 of 3,417 (32%) | 32% |
| Images that show a face | 404 of 3,417 (12%) | 12% |
| Faces in each (distinct images) | 918 / 349 = 2.6 | 3 |
| Emblems per likely image (distinct images; not adjustable) | 451 / 583 = 0.8 | 0.8 |

rag is mostly email. Phone photos differ: in "My Mobile Images" 35% of images show text and none an emblem.

## Requires in the target
Run plans (`enrichment_run` with `plan_id`, `depends_on`), the worker, the guided start, `FiletypeSelection`
([filetype-selection.md](filetype-selection.md)).

## Data model
`enrichment_run.findings` (JSONB, nullable), migration `0146_run_findings`. Older runs stay null; the page then shows
the analytic's description. `0147_emblem_unit` counts emblem matching in emblems instead of images.

## Files
- schemas: `ingestion/run_plan.py` (`required_steps`, `plan_outlook`, `PlanRun.requires`, `PlanRun.findings`,
  `FindingKind`, `StepFinding`, `EstimateRequest.assumptions` and `left_out`), `ingestion/estimation.py`
  (`EstimateAssumptions`, `files_to_come`, `findings_workload`, `SWEEP_STEPS`, `EnrichmentWorkload.expected_units`),
  `ingestion/enrichment.py` (the filetypes tables are read from).
- datastores: new `postgres/repositories/step_findings.py`; `repositories/enrichment_run.py` (claiming, cancelling and
  requeueing by `requires`; `finish_run` stores findings, requeue clears them; `get_sweep_backlogs`); `tables/enrichment_run.py`.
- orchestration: `estimate_enrichments.py`; `cli.py`, `match_faces.py`, `cluster_faces.py` (runs count the faces, emblems
  and table files gone through, not only those matched); `sample_files.py`, `computer_check.py`, `assets/portrait.jpg`
  (faces and logos in the system check).
- api: `routes/enrichments.py` (`assumptions` in the config), `routes/datasets.py`.
- frontend: `features/start/` (`findings.ts`, `processing-progress.tsx`, `time-factors.tsx`, `file-filter.tsx`,
  `choose-analytics.tsx`, `analytic-info.tsx`), `components/filter-group.tsx` (`FilterTree`, shared with Search),
  `features/datasets/enrichment-steps.ts` and `request-types.ts` (texts).

## Tests
`test_step_findings.py`, `test_claim_order.py`, `test_requeue_plan.py`, `test_estimation.py`, `test_run_plan.py`.
