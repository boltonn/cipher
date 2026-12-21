# Travel-only events: integration notes

**Built** 2026-12-20. How it works: [entities.md](../entities.md) (Events, "Travel only").

## What it adds
`cipher extract-events --llm --travel-only` finds trips and stays only. A one-label GLiNER filter
(threshold 0.5) sends about 5% of a corporate mailbox to the LLM instead of about 70%, and the LLM runs
a travel-only prompt. Files it reads are labelled with a new built-in `travel` content tag.

## Requires in the target
The LLM events pass with its GLiNER gate (`gate_text_events_workflow`, `extract_text_events_workflow`,
`EVENT_GATE_LABELS`), pyprompt with the `events` pack, built-in tag definitions (`BUILT_IN_TAGS`).

## Data model
No table change. `0121_travel_tag_definition.py` seeds the `travel` row in `tag_definition`
(icon `plane`). Re-create it on the target's head.

## Files
- schemas: `graph/event.py` adds `TRAVEL_FILE_TAG` and `TRAVEL_EVENT_TYPES`; `interaction/tag.py` adds
  the `travel` `TagDefinition`; `ingestion/dataset_request.py` `EventExtractionParams` adds
  `travel_only` and makes `gate_threshold` optional (None = default per mode).
- pyprompt: new `prompts/travel_events/v1.md`; `schemas.py` adds `LlmTravelEvent` (event_type limited
  to travel | lodging) and `LlmTravelEventOutput` (events only); `prompts/registry.py` registers
  `TRAVEL_EVENTS`; `runner.extract_events(..., travel_only=)` picks the pack and returns no memberships.
- orchestration: `extract_events.py` adds `TRAVEL_GATE_LABELS`, `DEFAULT_TRAVEL_GATE_THRESHOLD`,
  `gate_scorer()`, and a `tag` parameter on `gate_text_events_workflow`, `tag_event_files`,
  `get_event_gate_report`; `extract_text_events_workflow(travel_only=)`. `cli.py` `extract-events`
  adds `--travel-only`, and `--gate-threshold` defaults by mode.
- frontend: `features/datasets/request-types.ts` adds the "Travel only" switch; the pre-filter
  threshold is optional.
- datastores/API: `PostgresEnrichmentRepository.gated_stage_counts(scored_tags=...)` takes several tags
  (was `scored_tag`); `api/routes/enrichments.py` `_event_stages` passes `event` and `travel`, so the
  processing page counts a travel pass's scored files.
- tests: `pyprompt/tests/test_templating.py`, `cipher-orchestration/tests/test_event_gate.py`.
- docs: `entities.md`, `cli.md`.

## Order
1. Migration, then schemas. 2. pyprompt pack and runner. 3. orchestration and CLI. 4. Frontend.

## Check it works
`pytest analytics/pyprompt/tests/test_templating.py libs/cipher-orchestration/tests/test_event_gate.py`;
run `cipher extract-events --dataset-name <small mail dataset> --llm-only --travel-only`: the gate
report at the end has `"tag": "travel"` and a pass rate of a few percent; events are travel/lodging only.

## Gotchas
- The travel pass completes the files' `event_extraction`, so a full pass afterwards needs
  `reset-events` first (which drops the travel events too).
