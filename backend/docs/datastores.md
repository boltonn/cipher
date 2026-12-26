# Datastores

Where data lives and which store answers each read. **Postgres is the source of truth and handles every
write and all processing.** Elasticsearch and Neo4j are optional read models built from it that can be
dropped and rebuilt at any time.

| Store | Role | Needed |
|---|---|---|
| Postgres (pgvector, pg_search, PostGIS, pg_trgm) | every table, every write, all pipeline steps | always |
| Elasticsearch 8+ (`analysis-icu`, `analysis-smartcn`) | can serve every API read | only if a repository is put on it |
| Neo4j 5 | can serve graph traversal | only if `graph` is put on it |

Elasticsearch earns its place in large multilingual deployments: ICU folding, per-language analyzers,
Cyrillic↔Latin transliteration on names ("Грегори Уэксли" finds "Gregory C. Wexley"), filtered kNN at
scale and cheap aggregations.

---

## 1. Repositories and the registry

A **repository** is one interface, reads and writes, in `cipher.datastores.base` (`entity`, `mention`, `file`, …), one
to one with a Postgres repository class. For each:

- `base/{name}.py` holds the ABC with the **read** methods the API calls;
- `PostgresXRepository` subclasses it and also carries the writes and processing methods;
- `ElasticsearchXRepository` / `Neo4jGraphRepository` implement the same reads and return the same
  `cipher-schemas` models.

Routes read and write through the repository the registry selects (`*RepositoryDep`, `deps/datastores.py`), so
switching a backend changes no route. Pipeline steps use the Postgres classes. Repositories only Postgres has
(emblems, enrichments, groups, identity documents, translations, graph analytics) have an interface too, but are not
registered yet.

**Elasticsearch writes are not built yet.** Each is marked `@planned`, so an edit on a repository set to Elasticsearch
answers 501; nothing is quietly written to Postgres instead. When building one, write with `refresh="wait_for"` so the
change is searchable when the call returns. Elasticsearch has no transaction over several documents, so there a
request that makes several changes can be left half done.

**Rules for a repository ABC:** each public method is one the API uses, read or write (on the ABC), or
processing (Postgres only); ABC methods take and return `cipher-schemas` models or primitives,
never tuples, ORM rows or dicts; no session or SQL in a signature; routes reach data only through
repositories; schema management stays outside the ABC; a repository never commits: the
request or pipeline step that called it does, once
([one transaction per request](integration/fastapi-lifespan-dependencies.md#one-transaction-per-request)).

**The registry** (`cipher-datastores/registry.py`) lists, per repository and backend, `implemented`,
`planned` or `unsupported`. Class paths are strings imported only when selected, so a deployment without
the Elasticsearch or Neo4j client never imports them; a missing client fails with the extra to install.

Two levels of "not there":

1. **At startup**, a repository configured on a backend that doesn't implement it stops the API, listing
   every bad combination at once.
2. **At request time**, a method marked `@planned` or `@unsupported` raises `BackendNotImplementedError`,
   returned as **501** with `code` `notImplemented` / `notSupported`; the frontend shows its "Not
   available here" page.

`cipher datastores` prints the repository × backend matrix with the configured backend starred, and
every planned or unsupported method.

### Configuration

```bash
DATASTORE__BACKEND=postgres                                         # default for every repository
DATASTORE__OVERRIDES='{"chunk_retrieval": "elasticsearch", "graph": "neo4j"}'
ELASTICSEARCH__HOST=...  ELASTICSEARCH__USERNAME=...  ELASTICSEARCH__PASSWORD=...
NEO4J__URI=bolt://localhost:7687  NEO4J__PASSWORD=...
```

With everything on Postgres the API never contacts Elasticsearch or Neo4j. Pipelines read the same
settings; only `chunk_retrieval` matters there.

### Status

Every registered repository has an ABC, a Postgres implementation and an Elasticsearch implementation whose
searches and lists are built. Its writes, and some reads only edit pages used (relationship evidence, for one), are
still `@planned`. Graph traversal (`neighbors`, `traverse`, `top_connections`) is deliberately unsupported there, so
put `graph` on `postgres` or `neo4j`. Not registered: `emblem`, `enrichment`, `graph_analytics`, `group`,
`identity_document` and `translation` (interface, Postgres only); `enrichment_run`, `entity_name_key`, `contact` and
`database_metrics` (no interface).

---

## 2. Elasticsearch read model

### Index shapes

Indices are shaped for what the pages show, not copied table by table. Names are `cipher-{name}-v{n}`
behind the alias `cipher-{name}`; a mapping change builds a new version and swaps the alias (the
Elasticsearch equivalent of a migration). Relational data is handled three ways:

1. **Nested in the document that is filtered by it**: a chunk's mentions, an event's participants and
   places, a file's tags.
2. **Denormalized labels for display**: entity name and type on mentions and relationships, file name on
   mentions, person name on faces.
3. **Fetched by id** when a page shows another object in full (`mget`, two or three round trips by key).

| Index | One document per | Notes |
|---|---|---|
| `cipher-chunks` | chunk | text, embedding (BBQ), its mentions' entities/types, its file's tags, its email's parties |
| `cipher-files`, `cipher-texts` | file / extracted text | path-hierarchy tokenizer for browse; text stored, not chunk-indexed |
| `cipher-entities` | entity | `display_name` multi-field (ICU, per-language, transliterated, edge-ngram, name key), `ancestor_ids` for the org tree, evidence counts |
| `cipher-mentions`, `cipher-name-groups` | mention / unresolved name group | name groups precomputed: grouping 38k at query time exceeds ES memory limits |
| `cipher-entity-matches`, `cipher-relationships`, `cipher-relationship-candidates`, `cipher-mention-relationships` | row | ids plus labels and evidence |
| `cipher-emails` | message | copies folded in, so email counts are distinct messages |
| `cipher-images`, `cipher-faces`, `cipher-persons`, `cipher-face-matches` | row | embeddings (BBQ) |
| `cipher-events`, `cipher-locations`, `cipher-tables`, `cipher-tags`, `cipher-users`, `cipher-datasets`, `cipher-search-records`, `cipher-comments` | row | `geo_shape` / `geo_point` on locations |

Every content document carries the datasets it belongs to, and the client (`ScopedElasticsearch`) limits
every request of a restricted user to them, whatever the repository asked
([access-control.md](access-control.md#elasticsearch-and-neo4j-the-same-scope)); repositories add only
the datasets the user picked. Analyzers are in `elasticsearch/mappings/analyzers.py`.

### Sync

Sync follows what changed, so its cost tracks the change, not the corpus. Every table a read model reads
has a change column moved by one trigger (`cipher_touch`, `postgres/tables/changes.py`), so no write
path can forget. Statement-level triggers (`PARENT_TOUCHES`) also mark a parent changed when its child
rows are deleted or moved (an entity's evidence counts, an event's participants), with `SKIP LOCKED` so
parallel pipeline workers never wait on each other.

Every index's mapping (`IndexSpec`) is in `elasticsearch/indices.py`, so a repository that searches
another's index imports it from there, not from that repository. Each index has one `Projection` next to
its repository: the only code that shapes its documents. It runs in two places:

- **`cipher sync-search`** after pipeline steps and as a periodic safety net. Rows changed since the
  index's watermark (kept in its `_meta`, re-read with a two-minute overlap); `--index`, `--dataset-id`,
  `--rebuild` (new index, then alias swap), `--reconcile` (delete documents whose rows are gone; also
  automatic when an index holds more documents than Postgres has rows).
- **After every API write**, when any repository is on Elasticsearch: the request session records the
  tables it touched (ORM writes, and the tables named in raw `INSERT INTO` / `UPDATE` / `DELETE FROM` SQL)
  and the indices fed by them catch up with `refresh=wait_for` before the response, so the next request
  sees the change. Deleted rows are captured by Postgres (`postgres/deletions.py`, migration
  `0116_capture_deleted_rows`): a row trigger on every table an index is built from records the document
  key in a temporary table, only when the transaction sets `cipher.capture_deletes` (the projecting session
  does), so raw SQL, trigger-function and `ON DELETE CASCADE` deletes all remove their documents. Over
  10,000 deleted rows of one table reconcile that index instead. Derived indices (emails, name groups,
  signatures) still drop stale documents on the next `cipher sync-search`. Access grants and revokes go the same way. This runs unrestricted, as
  the sync does: documents are built from every row, not the writer's view.

Pipeline writes appear after the next `cipher sync-search`. Membership changes made outside the API (an
entitlement sync) apply after the next sync and the API's membership cache (`ACCESS_CACHE_SECONDS`).

### Keeping both backends identical

`api/tests/test_postgres_elasticsearch_match.py` (dev Postgres + Elasticsearch from `.env`; skips when
Elasticsearch isn't reachable; runs on the dataset with the most mentions) syncs, then requires identical results from
both backends for every exact-result method. To make that possible, Postgres was made deterministic rather
than Elasticsearch approximate: every list has an `id` tie-breaker; text sorts use `COLLATE "C"`;
`ILIKE` escapes match ES `wildcard`; distinct counts use a paged composite aggregation, never
`cardinality`; `pg_trgm` similarity is reimplemented exactly; assembly shared by both lives in `base/`.
Name search is compared by overlap, since Elasticsearch matches across scripts on purpose. Any method
without a contract case is not done.

---

## 3. Vectors

Every vector index is quantized and every similarity search is nearest-neighbour: Elasticsearch BBQ
(`bbq_hnsw`, rescored on the floats) and Postgres HNSW on `binary_quantize(embedding)` (a Hamming
shortlist re-ranked on the floats, `postgres/vectors.py`). A search ranks the `window` nearest
neighbours, then applies `min_similarity` and its sort; totals count matches within the window.

The search functions' default parameters, in `cipher/datastores/vector_search.py` (code, not configuration:
change them there, with a measurement):

| Default | Value | |
|---|---|---|
| `WINDOW` | 1000 | neighbours a search ranks |
| `IMAGE_OVERSAMPLE`, `FACE_OVERSAMPLE` | 20 | Postgres candidates per wanted hit |
| `CHUNK_OVERSAMPLE` | 4 | 2,000 candidates for the 500-chunk pool: 0.98 of the top 10 in ~70 ms on 1.2M chunks (10 = 5,000, ~220 ms, same top 10) |
| `EXACT_SCAN_LIMIT` | 20,000 | Postgres: at most this many rows in scope are ranked exactly, without an index |
| `MAX_SCAN_TUPLES` | 100,000 | Postgres: rows an iterative HNSW scan visits before it gives up |
| `RESCORE_OVERSAMPLE` | 3 | Elasticsearch |

Recall: images recall@25 0.985 and faces 1.0 against exact search; chunks 0.98 of the top 10 and 0.983 of the 500-chunk pool against a 20,000-candidate re-rank.

---

## 4. Neo4j graph store

`Neo4jGraphRepository` (`cipher-datastores[neo4j]`) implements graph traversal in Cypher and inherits
everything else from the Postgres repository, so results match edge for edge. Labels are entity types
(`:Person`, `:Selector`, …), relationship types are the ontology's (`EMAILED`, `HAS_SELECTOR`, …).
`cipher sync-graph [--dataset] [--rebuild]` copies nodes and edges changed since its watermark and sweeps
deletes and merges; run it after the pipeline and after review sessions. Graph analytics always run
from Postgres ([entities.md](entities.md) §4).

**When to turn it on:** interactive multi-hop or path queries over 10M+ edges regularly miss ~1 s, analysts
want ad-hoc pattern queries that are awkward in SQL, or many concurrent traversals load the primary. At
`rag` size (37.7k nodes, 9.2k edges, synced in 17 s) it is no faster than Postgres (15–290 ms vs 8–90 ms).

## 5. Numbers

| What (dev data) | Time |
|---|---|
| Full sync: 37.7k entities, 580k mentions, 38.9k name groups, 6.9k matches, 9.2k relationships | ~4 min |
| Incremental sync after a few API edits | ~1 s |
