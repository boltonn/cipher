# Elasticsearch and Neo4j dataset scope: integration notes

**Built** 2026-12-18. How it works: [access-control.md](../access-control.md#elasticsearch-and-neo4j-the-same-scope).

## What it adds
Repositories served from Elasticsearch or Neo4j enforce the request's dataset scope the way Postgres
row-level security does: one enforcement point per backend, so no repository method can forget a filter.
A document of a dataset the requester can't read never comes back, including by id (not found).

## Requires in the target
- The request scope: `postgres/scope.py` (`Scope`, `restrict_to`, `current_scope`), set per request by the
  API's dataset access dependency.
- The Elasticsearch read model (`elasticsearch/read_model.py`, `sync.py`, `write_through.py`, a `Projection`
  per index) and, for Neo4j, `neo4j/graph.py` with `dataset_ids` on nodes and edges.
- elasticsearch-py 8.x: every API method (namespaced ones too) calls the root client's
  `perform_request(method, path, *, params, headers, body, endpoint_id, path_parts)`, and `options()`
  rebuilds the client with `type(self)`.

## Data model
No Postgres changes. Elasticsearch documents gain fields:
- `cipher-events`, `cipher-relationships`: `search.dataset_ids` (the row's `dataset_ids`).
- `cipher-persons`: `search.dataset_ids` (its entity's).
- `cipher-locations`: `search.dataset_ids` (its `dataset_id` plus those of entities with `location_id` = it).
- `cipher-comments`: `search.dataset_ids` (what it's on: dataset / file / image / entity).
- Explicit `keyword` mappings for `dataset_id` on files, email signatures, name groups, entity matches,
  relationship candidates, table mappings and dataset profiles (were dynamic keywords already).

## Files
- datastores, new: `elasticsearch/scope.py` (`ScopedElasticsearch`, `VISIBILITY`, `NOT_CONTENT`,
  `UnscopedRequestError`, `scoped_search`, `scope_filter`).
- datastores, changed:
  - `elasticsearch/client.py`: `get_client` returns `ScopedElasticsearch`.
  - `elasticsearch/write_through.py`: `project_changes` lifts the scope (`restrict_to(None)`) while it
    projects and restores it after.
  - `elasticsearch/repositories/event.py`, `graph.py`, `person.py`, `location.py`, `comment.py`: the new
    `search.dataset_ids` in the spec and `_build`; `location.py` and `comment.py` gain `changed_sql`
    cascades (entity / file / image changes) and `tables`.
  - `file.py`, `mention.py`, `mention_relationship.py`, `entity_match.py`, `relationship_candidate.py`,
    `table_mapping.py`, `dataset_profile.py`: `"dataset_id": KEYWORD` in the spec.
- tests: `libs/cipher-datastores/tests/test_elasticsearch_scope.py` (every index classified; dataset field
  mapped as keyword; filter injected for a scoped request, not for an unrestricted one; by-id hidden;
  unscopable requests refused; Neo4j walk passes the scope).
- docs: `access-control.md` (Elasticsearch and Neo4j section), `datastores.md` §2.

## Config, services, dependencies
None.

## Order
1. Copy `scope.py` and switch `get_client`; the projection changes and the write-through change go in the
   same step.
2. Re-project the five indices whose documents gained `search.dataset_ids`:
   `cipher sync-search --rebuild --index events --index relationships --index persons --index locations --index comments`.
   Until then a restricted user sees none of their documents (unrestricted users are unaffected).

## Check it works
- `uv run --no-sync pytest -q libs/cipher-datastores/tests/test_elasticsearch_scope.py`.
- With a repository on Elasticsearch, as a non-admin member of one dataset: lists show only that
  dataset's rows, and `GET` of an entity / face / event of another dataset returns 404.

## Gotchas
- A new index must go in `VISIBILITY` (with a keyword dataset field) or `NOT_CONTENT`, or every restricted
  request on it raises `UnscopedRequestError`; the test fails first.
- A request touching two indices with different dataset fields is refused; split it.
- Top-level `knn` is not limited by `query`: the filter goes into each kNN's `filter` as well, and a
  kNN-only search gets no `query` added (that would turn it into a union with every visible document).
- `bulk` / `index` / `create` pass unchecked: they are projections of rows Postgres already allowed.
- The write-through projection must run unrestricted. Under the writer's scope it built documents from
  only the rows the writer could see (an entity's evidence counts, a location's datasets) and wrote those
  views into the shared index.
