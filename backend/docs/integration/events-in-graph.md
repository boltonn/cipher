# Events in the graph: integration notes

**Built** 2026-12-13. How it works: [entities.md](../entities.md) §5 "Events in the graph";
[ontology.md](../ontology.md) §1.

## What it adds
Extracted events stop being graph nodes. An analyst adds the ones worth following (**Add to graph**
on the event panel); that makes an `event` **entity** sharing the event's id, joined to its resolved
participants by `participant_in`. Before, every event with a resolved participant was drawn (a
person's graph filled with food orders and deliveries) and text-search graph expansion walked
through them. The `includeEvents` graph option and the `/graph` Events switch are gone; `event` is an
ordinary entity type under Nodes.

## Requires in the target
The events layer (`event`, `event_participant`, `resolve-event-links`), the entity layer with the
location shared-id bridge (`entity.location_id`), the read-time `participant_in` edge in
`PostgresGraphRepository._participant_edges`, comments on entities.

## Data model
`entity.event_id varchar UNIQUE REFERENCES event(id) ON DELETE CASCADE`: set to the entity's own id
when the event is added. Migration `0091_entity_event_bridge` (revises `0090_run_log_tail`). No
backfill: no event is in the graph after the migration.

## Files
- schemas `graph/ontology.py`: `EntityType.EVENT` (no mention attributes, so no NER label resolves
  to it); `TypeSpec` + `ENTITY_EXAMPLES` entries; `GraphNodeType = EntityType` (was its own enum with
  `EVENT`); `participant_in` `allowed_dst = [event]`, description says "added to the graph".
  `graph/entity.py`: `Entity.event_id`. `graph/event.py`: `EventWithLinks.is_in_graph`.
  `graph/entity_relationship.py`: `GraphNode` docstring.
- datastores `tables/entity.py`: `event_id` column. `repositories/entity.py`: `add_event` (idempotent,
  `source = manual`, verified, event's dataset), `remove_event`, `detail_dicts` returns the event row for
  an event entity (not in `_DETAIL_TABLE`, so `PATCH /entities/{id}/detail` can't edit events).
  `repositories/graph.py`: `_participant_edges` joins `entity.event_id` (only added events), the
  separate event-node lookup in `_graph_nodes` is gone, `include_events` removed from `traverse`
  (also `base/graph.py`, `elasticsearch/repositories/graph.py`). `repositories/event.py`:
  `delete_extracted_by_dataset_id` keeps added events; `update_event` copies a new title to the
  entity's display name; `delete_events` also drops the entity's tags (the entity cascades).
- API `routes/events.py`: `POST /events/{id}/graph` → `Entity`, `DELETE /events/{id}/graph` (also
  deletes the entity's comments), `GET /events/{id}` sets `isInGraph`. `routes/entities.py`: the
  `includeEvents` query param removed from `GET /entities/{id}/graph`. `agent/tools.py`: `search_graph`
  description.
- pipelines: `extract_events.py`, `reset_events.py` docstrings.
- frontend: `features/entities/types.ts` (`ENTITY_TYPES` gains `event`, `GRAPH_NODE_TYPES = ENTITY_TYPES`),
  `components/entity-type-meta.tsx` (event moved into `ENTITY_TYPE_META`, lime), `ontology-reference.tsx`
  (no `participantIn` special case); `features/graph/hooks/use-graph-explore.ts` and
  `components/explore-display-panel.tsx` (no `includeEvents`); `features/events/api.ts`
  (`addToGraph`, `removeFromGraph`, `useEventInGraph`), `types.ts` (`isInGraph`),
  `components/event-detail-sheet.tsx` (`GraphMembership` buttons; `onGone` prop so the event's own page
  leaves for `/events` once the event is removed or marked invalid; `ParticipantRow`, `TypeBadge` exported), new `components/event-dossier.tsx`; `app/(app)/entities/[id]/page.tsx` renders
  `EventDossier` for an event entity.
- docs: `entities.md` §3 + §5, `ontology.md`, `glossary.md` (participant_in, add to graph),
  `running-analytics.md`, `cli.md`, `chat-agent.md`, `analytics/pyprompt/README.md`.

## Config, services, dependencies
None.

## Order
1. Schemas and the table column, then the migration (it takes an exclusive lock on `entity`: run it
   when no resolution job is running, or retry with a short `ALEMBIC_LOCK_TIMEOUT`).
2. Datastores and routes; restart the API.
3. Frontend.

## Check it works
`POST /events/<id>/graph` returns an entity with `entityType = event` and `eventId = id`;
`GET /entities/<id>/graph?depth=1` has a `participantIn` edge per resolved participant; a participant's
graph shows the event; `DELETE /events/<id>/graph` takes it out of both and the event still exists. A
person's graph has no event nodes otherwise. `/graph` Nodes lists Events like any other type.

## Gotchas
- The API must be restarted after the graph repository change; an old process keeps drawing every event.
- `entity.entity_type` is a non-native enum: raw SQL uses `'EVENT'`.
- Entity merges never touch event entities (sources must be provisional; an added event never is).
