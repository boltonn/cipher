# Elasticsearch read model

Status: design, not built. Chunk search already runs on either backend (see
[retrieval-architecture.md](retrieval-architecture.md) §6); this extends Elasticsearch support to
every read of the data.

## 1. Why

Large, multilingual deployments need better name and text matching and faster faceted search than
Postgres trigram/`tsvector` gives: ICU folding, per-language stemming, Cyrillic↔Latin
transliteration, kNN with filters at scale, and cheap aggregations.

## 2. The split

**Postgres keeps every write and all processing.** Pipeline steps, the runner, enrichment state
and resolution all read and write Postgres, exactly as they do now. Review actions (accept, reject,
merge, assign a face, tag, correct text) write Postgres too.

**Every read the API makes can be served from Elasticsearch.** That covers search, lists, detail
pages, review queues, graph views, facets, and app state: users, access, datasets, search history,
comments. After each write, the touched documents are re-projected into Elasticsearch, so the next
read reflects it.

**Postgres only:** the processing internals (enrichment state, runs, name keys, contacts) and
database metrics, which describe Postgres itself.

Elasticsearch is derived from Postgres and can be dropped and rebuilt at any time.

## 3. Repositories and the backend registry

One term: **repository**, one to one with the existing Postgres repositories. For each repository
the API reads from:

- `base/{name}.py` holds the ABC, e.g. `EntityRepository`, with the **read** methods the API calls
  (the pattern `ChunkRetrievalRepository` and `GraphRepository` already follow).
- `PostgresEntityRepository` subclasses it unchanged.
- `ElasticsearchEntityRepository` (or `Neo4jGraphRepository`, ...) implements the same signatures
  and returns the same `cipher-schemas` models. Which indices it reads is its own business: one
  repository may read several indices, and one index may serve several repositories.

Write methods stay on the Postgres class only. In the API, read routes depend on the
registry-selected repository (`EntityRepositoryDep`, `deps/datastores.py`); write routes keep
depending on the Postgres class (`EntityDatastoreDep`, `deps/postgres.py`). A route switches to the
`*RepositoryDep` only when every method it calls, directly or through a helper, is on the interface. Orchestration (`resolve-entities`, extraction steps, the runner) always uses the Postgres
classes, because processing must read what it just wrote. Routes, the chat agent and the frontend
do not change.

### Repository shape

Extracting the ABCs is also a test of whether the repositories are clean. Where an Elasticsearch
implementation feels awkward, the cause is usually the repository's shape, not the backend. Signs
of that today:

- 20 methods across 10 repositories return tuples or loose dicts (`owned_selectors` →
  `list[tuple[str, str, str]]`) instead of `cipher-schemas` models.
- The large repositories (`entity`, `mention`, `face`, `file`: about 30 methods each) mix API
  reads, API writes and processing internals in one class.
- `PostgresDatasetRepository` carries `create_table`/`delete_table`, which are schema management.
- Three route files use ORM tables or a raw session directly (`routes/tables.py`, `routes/files.py`,
  `routes/search.py`).

Rules for the ABC, applied repository by repository before its Elasticsearch class is written:

1. Each public method is one of: **API read** (goes on the ABC), **API write** (Postgres class),
   **processing** (Postgres class, called only by orchestration).
2. ABC methods take and return `cipher-schemas` models or primitives, never tuples, ORM rows or
   untyped dicts. A method that returns a tuple gets a model.
3. No storage concepts in a signature: no session, SQL fragment or `where` list (e.g.
   `_list_stats(..., mention_where: list)` stays private to Postgres).
4. Routes reach data only through repositories.
5. Schema management (`create_table`, `ensure_schema`) is a backend concern, outside the ABC.

The fixes happen in the Postgres repositories first and improve them whether or not Elasticsearch
ships.

Done so far (each `base/{name}.py` subclassed by its Postgres class, and its read routes, helpers
and the chat agent typed against it):

| Repository | API reads (on the ABC) | Fixed | Removed (no callers) |
|---|---|---|---|
| `chunk_retrieval` | existing ABC + `summary_for` | `GET /files/{id}/summary` reads it, not the orchestration helper with a raw session | |
| `file` | 9 | `folder_summary` → `FolderListing`, `find_files` → `PaginatedFileResponse`; four internal helpers made private | `create_tables`, `delete_tables`, `get_file_by_sha256`, `delete_file`, `get_files_by_dataset`, `get_stratified_samples` |
| `extracted_text` | 4 | `get_conversation_emails` / `get_subject_candidates` → `ConversationEmailText` | `create_table` |
| `entity` | 12 | `owned_selectors` → `OwnedSelector` | `create_table`, `get_count`, `get_selector_detail`, `list_selectors`, `refresh_selector` |
| `mention` | 8 | `unresolved_name_group_page` → `PaginatedUnresolvedNamesResponse`, `names_for_entity` → `ResolvedName`, `header_addresses_for_name` → `HeaderAddress`, `name_group` → `NameGroupSummary` | `create_table`, `get_count`, `get_unresolved_batch`, `count_unresolved` |

Routes no longer reaching around repositories: `/search/config` reads installed extensions through
`database_metrics.installed_extensions`; `/tables/mappings` passes `None` ("all datasets") to
`list_summaries` instead of querying `DatasetTable`. Still to fix: `table_mapping.for_table` returns
`tuple[dict | None, list]`, and `base/graph.py` carries two writes (`upsert_relationship`,
`delete_relationship`) that belong on the Postgres class.

`mention.chunk_ids_for_filter`, `file_ids_for_values` and `file_ids_for_entities` are not on the ABC:
they are Postgres helpers for chunk retrieval, replaced by nested `mentions` on Elasticsearch chunk
documents.

### Backend registry (built: `cipher-datastores/registry.py`)

The registry lists, per repository and backend, whether an implementation exists. It is where you
can see what runs where. Asking for a combination that does not exist gives a clear error, never a
silent fallback.

```python
class Backend(StrEnum):      # postgres | elasticsearch | neo4j
class Support(StrEnum):      # implemented | planned | unsupported

REPOSITORIES: dict[str, RepositorySpec] = {
    "entity": RepositorySpec(
        interface="cipher.datastores.base.entity:EntityRepository",
        backends={
            Backend.POSTGRES: "cipher.datastores.postgres.repositories.entity:PostgresEntityRepository",
            Backend.ELASTICSEARCH: Support.PLANNED,
            Backend.NEO4J: Support.UNSUPPORTED,   # or Unsupported(reason="...")
        },
    ),
    ...
}
```

All 24 API repositories are registered; Postgres implements every one. Elasticsearch implements
`chunk_retrieval`, `entity`, `mention`, `entity_match` and `graph` (relationship lists; traversal is
`@unsupported` there -- use neo4j or postgres for it). Neo4j implements `graph`
(`Neo4jGraphRepository`, traversal in Cypher, the rest inherited from Postgres). Everything else on
Elasticsearch is `planned`; `cipher datastores` lists the planned methods inside implemented ones. `interface` is `None` until a
repository's ABC is extracted. `message` is not registered: messages are paused and their repository
only ever existed on Elasticsearch.

Keys are the repository name without backend prefix or `Repository` suffix
(`PostgresEntityMatchRepository` → `entity_match`); the module has the same name (`graph.py` holds
`PostgresGraphRepository`).

Class paths are strings, imported only when selected, so a deployment without the Elasticsearch or
Neo4j client never imports them. A missing client raises an error naming the extra to install
(`cipher-datastores[elasticsearch]`).

**Two levels of "not there":**

1. **Repository level, at startup.** `datastores_lifespan` (`deps/datastores.py`) runs
   `registry.check` and refuses to start, listing every bad combination at once, e.g.
   `entity: elasticsearch is planned, not implemented`.
2. **Method level, at request time.** The repository exists on that backend but one method is not
   built yet, or never will be. The method is still declared, so the ABC is satisfied and the gap is
   visible in code:
   ```python
   class ElasticsearchEntityRepository(EntityRepository):
       @planned
       async def organization_tree(self, entity_id: str) -> OrganizationTree: ...

       @unsupported(reason="...")
       async def some_method(self, ...) -> ...: ...
   ```
   Calling it raises `BackendNotImplementedError` (`cipher-schemas` `_base/exceptions.py`), which the
   API returns as **501** with `code` `notImplemented` (planned) or `notSupported` (never), plus
   `repository`, `backend` and `method`. The frontend shows its "Not available here" status page.

`cipher datastores` prints the repository × backend matrix with the configured backend starred, and
every `@planned` / `@unsupported` method of an implemented backend, read from the classes.

### Configuration

```bash
DATASTORE__BACKEND=postgres                                  # default for every repository
DATASTORE__OVERRIDES='{"chunk_retrieval": "elasticsearch", "graph": "neo4j"}'
NEO4J__URI=bolt://localhost:7687  NEO4J__PASSWORD=...         # only when a repository is on neo4j
```

`RETRIEVAL__BACKEND` is gone: setting it fails at startup with the replacement above
(`RETRIEVAL__TEXT_RANKER` and the graph-expand cap stay). The short-lived `GRAPH__BACKEND` folded
in the same way, with its connection block now `NEO4J__*`. Elasticsearch is only contacted when some
repository is on it; with everything on Postgres, the API starts without it. Orchestration reads the
same `DATASTORE__*` (only `chunk_retrieval` matters there: processing always uses Postgres).

**Access:** every Elasticsearch repository applies the caller's accessible dataset ids
(`DatasetAccessDep`) as a required `terms` filter on `dataset_ids`, inside the repository, never
left to the route.

## 4. Inventory

Every data `GET` (plus the `POST` searches), by repository and the indices it reads.

| Repository | Indices | Endpoints |
|---|---|---|
| `chunk_retrieval` | `text_chunks` | `POST /search/text`, `/semantic`, `/hybrid`, overview text lane, chat agent tools; `GET /documents/chunks/{id}`, `/emails/chunks/{id}` |
| `file` | `cipher-files` | `GET /files/{id}`, `/children`, `/summary`; `/datasets/{id}/browse`; `/search/source-facets` |
| `extracted_text` | `cipher-texts` | `GET /files/{id}/email`, `/conversation`, `/text`, `/table` |
| `global_search` | `cipher-files`, `cipher-entities`, `cipher-events`, `cipher-locations` | overview files, entities, events and places lanes |
| `entity` | `cipher-entities` | `GET /entities`, `/search`, `/breakdown`, `/{id}`, `/{id}/profile`, `/names`, `/related`, `/selector-evidence`, `/structure*` |
| `mention` | `cipher-mentions` | `GET /mentions`, `/mentions/{id}`, `/mentions/unresolved-names`, `/entities/{id}/mentions` |
| `name_suggestion` | `cipher-mentions` | `GET /entities/name-suggestions/*` |
| `entity_match` | `cipher-entity-matches`, `cipher-match-groups` | `GET /entities/matches`, `/matches/groups`, `/{id}/merge-candidates`, `/mentions/{id}/resolution` |
| `graph` | `cipher-relationships` | `GET /entities/{id}/relationships`, `/{id}/graph` |
| `relationship_candidate` | `cipher-relationship-candidates` | `GET /entities/relationship-candidates`, `/relationship-candidates/{id}/evidence` |
| `mention_relationship` | `cipher-mention-relationships` | `GET /mention-relationships`, `/email-signatures*` |
| `image` | `cipher-images` | `GET /images/{id}`, `/{id}/files`, `/search/{id}`, `/filetypes`, `/files/{id}/image`; overview images lane |
| `face` | `cipher-faces` | `GET /faces/{id}`, `/faces/search/{id}`; overview faces lane |
| `face_match` | `cipher-face-matches` | `GET /faces/matches` |
| `person` | `cipher-persons`, `cipher-faces` | `GET /persons`, `/persons/{id}`, `/{id}/representative-faces`, `/{id}/merge-candidates` |
| `event` | `cipher-events` | `GET /events`, `/calendar`, `/months`, `/categories`, `/participants`, `/places`, `/tags`, `/{id}`, `/{id}/participants`, `/{id}/places` |
| `location` | `cipher-locations` | `GET /locations`, `/categories`, `/{id}` |
| `table_mapping` | `cipher-tables` | `GET /tables/{sha256}`, `/tables/mappings`, `/mappings/{id}` |
| `tag` | `cipher-tags` | `GET /tags`, `/tags/names`, `/tags/stats` |
| `message` | `messages` | already Elasticsearch only (`postgres: unsupported` until messages return) |

| `user` | `cipher-users` | `GET /users/me`, `/me/datasets`, `/me/selected-datasets`, `/admin/users*`; every request's access check |
| `dataset` | `cipher-datasets`, `cipher-files` | `GET /datasets`, `/{id}`, `/{id}/users`, `/{id}/stats`, `/{id}/staging` |
| `dataset_profile` | `cipher-datasets` | `GET /datasets/profile`, `/profile/brief` |
| `search_record` | `cipher-search-records` | `GET /search/history`, `/history/{id}` |
| `comment` | `cipher-comments` | `GET /comments` |

**Access must not lag.** `user` serves the access check on every request, so grant and revoke
write with `refresh=wait_for`, and the dataset document carries its `user_ids`. A revoke takes
effect on the next request, not the next sync.

Not registered (processing internals, read and written by the pipeline): `enrichment`,
`enrichment_run`, `entity_name_key`, `contact`. Also `database_metrics`, which reports on
Postgres itself; an Elasticsearch deployment would report index stats as a separate thing.

Byte streams (`/view`, `/thumbnail`, `/preview`) only need the storage URI, which the file, image
and face documents carry.

## 5. Index shapes

Indices are shaped for what the pages show, not copied table by table. Names are
`cipher-{name}-v{n}` behind an alias `cipher-{name}`. A mapping change builds a new version and
swaps the alias, which is the Elasticsearch equivalent of a migration.

**The relational parts are handled three ways:**

1. **Nested inside the document that is filtered by them.** Chunk docs get
   `mentions: [{mention_id, entity_id, entity_type, selector_type, selector_subtype, start, end}]`
   as a `nested` field, so entity, selector and type filters are ordinary clauses in the same ES
   query, with no Postgres lookup. Events nest their participants and places; faces carry
   `person_id`; files carry `tags`, `source_tags` and `message_states`.
2. **Denormalized labels for display**, so a result row renders without a second fetch: the
   entity's name and type on mentions and relationships, the file name and path on mentions, the
   person name on faces.
3. **Looked up by id at the application level** when a page shows another object in full: the
   entity profile fetches its relationships from `cipher-relationships` with a `terms` query, and
   then those entities by id with `mget`. Two or three round trips, all by key.

| Index | Document | Notable fields |
|---|---|---|
| `text_chunks` | one chunk (exists) | add nested `mentions` |
| `cipher-files` | one file | `name`, `path` (path-hierarchy tokenizer for browse), `parent_id`, `filetype_group`, `sha256`, `tags`, `source_tags`, `message_states`, `is_encrypted`, `uri`, `date_*` |
| `cipher-texts` | one extracted text per file | full `content` (stored, not chunk-indexed), email headers, `conversation_id`, subject keys, table JSON, `is_mentions_corrected` |
| `cipher-entities` | one entity | `display_name` (multi-field: ICU, per-language, transliterated, edge-ngram, `normalize_name` keyword), `aliases`, `entity_type`, `is_provisional`, `selectors`, `parent_id` plus `ancestor_ids` (org tree in one query), counts Mentions·Files·Relationships, `dataset_ids` |
| `cipher-mentions` | one mention | `text`, `name_key`, `entity_id` plus label, `file_id` plus name, `chunk_id`, offsets, `snippet`, `source`, `is_verified`, `date_*` |
| `cipher-entity-matches` | one `entity_match` | `mention_id`, candidate entity plus label, score, `explanation`, `status`, `decision_source` |
| `cipher-match-groups` | one name group (Resolve tab row) | `name_key`, member count, top candidates, feature chips, `status` |
| `cipher-relationships` | one relationship | `source_id`/`target_id` plus labels and types, `relationship_type`, evidence counts, `date_*` |
| `cipher-relationship-candidates`, `cipher-mention-relationships` | one row each | ids plus labels, evidence |
| `cipher-images` | one image per sha256 | `embedding`, `tags`/`predicted_tags`, `date_taken`, `point`, `file_ids`, `uri` |
| `cipher-faces` | one face | `embedding`, `person_id` plus name, `quality_score`, `date_rejected`, `image_id`, bounding box, `uri` |
| `cipher-face-matches`, `cipher-persons` | one row each | candidate plus score; person plus representative face ids |
| `cipher-events` | one event | multilingual `title`/`description`, `category`, dates, nested participants and places, `tags` |
| `cipher-locations` | one location | `name`, `category`, `geometry` (`geo_shape`), `point`, `entity_id` |
| `cipher-tables`, `cipher-tags` | one row each | as the tables |

Every document carries `dataset_ids` for the access filter. Entities and locations with a null
`dataset_id` get the datasets they are mentioned in.

Analyzers come from `elasticsearch/mappings/analyzers.py`. Name fields add `icu_transform`
(`Any-Latin; Latin-ASCII`) so `Болтон` and `Bolton` match. Arabic and Persian analyzers need
adding to match the gazetteer's languages (ru/uk/en/zh/ar/fa/fr/es).

### What replaces the SQL

| Postgres | Elasticsearch |
|---|---|
| joins for filtering | `nested` queries on the filtered doc |
| joins for display | denormalized labels; `mget` by id |
| `GROUP BY` file (search pages) | `collapse` on `file_id` plus `cardinality`, as the chunk adapter already does |
| Resolve-tab grouping | precomputed `cipher-match-groups` docs, not query-time aggregation |
| exact counts | `track_total_hits: true`; per-entity counts precomputed on the entity doc |
| `WITH RECURSIVE` graph traversal | breadth-first in the repository, one `terms` query per hop, capped by `graph_expand_entity_cap` |
| org tree | `ancestor_ids` on each organization |
| pgvector / PostGIS | `dense_vector` kNN / `geo_point`, `geo_shape` |
| offset pagination | `from`/`size` up to 10k, `search_after` beyond (infinite scroll) |

## 6. Sync (built: `elasticsearch/sync.py`, `write_through.py`)

Sync is always driven by what changed, so cost tracks the size of the change, not the corpus. Every
table a read model reads has a change column kept by one trigger, `cipher_touch`
(`postgres/tables/changes.py`, migration 0061): ORM writes, Core updates, raw SQL and upserts all
move it, so no write path can forget.

Each index has one `Projection` (next to its repository): how to build documents for a set of ids,
the SQL listing ids changed since a time (its own rows plus cascades, e.g. an entity when its
mentions, selectors, matches or the files they are in change), and the SQL listing every id. It is
the only code that shapes documents. Two things run it:

1. **`cipher sync-search`**, after pipeline steps and as a periodic safety net:
   ```bash
   cipher sync-search                       # every index: rows changed since its watermark
   cipher sync-search --index mentions      # one index
   cipher sync-search --dataset-id <id>     # one dataset's documents
   cipher sync-search --rebuild             # new index from every row, then swap the alias
   cipher sync-search --reconcile           # always delete documents whose rows are gone
   ```
   Without `--reconcile/--no-reconcile`, a run deletes stale documents whenever an index holds more
   documents than Postgres has rows (one count each), which catches rows removed by `ON DELETE
   CASCADE` and by pipelines.
   The watermark is the time the last sync started, kept in the index `_meta` (no new table); each
   run re-reads two minutes before it, because a row carries its transaction's update time, not its
   commit time. A pipeline step that holds one long transaction should be followed by a sync.
2. **API writes.** When any repository is on Elasticsearch, the request session records the tables
   its writes touch (and the ids an ORM or Core `DELETE` removes); after each commit the indices fed
   by those tables catch up with `refresh=wait_for`, so the next request sees the change. Documents of
   rows removed by `ON DELETE CASCADE` go on the next `cipher sync-search`. With everything on
   Postgres the session is a plain one, with no overhead.

**Deleted and moved child rows.** A document built from child rows (an entity's evidence counts, an
event's participants, a person's face count, a chunk's entities) would otherwise never hear that a
child row is gone. Statement-level triggers (`PARENT_TOUCHES` in `postgres/tables/changes.py`,
migrations 0068, 0070 and 0072) mark the parent rows changed when child rows are deleted or point elsewhere,
using `FOR UPDATE SKIP LOCKED` so parallel pipeline workers never wait on (or deadlock over) a parent
another transaction is already changing. A name group has no row: a deleted unresolved mention marks
one remaining mention of its group instead. No extra table: the parent's own change column carries it.

Measured on the dev data: a full sync of entities (37.7k), mentions (580k), name groups (38.9k),
entity matches (6.9k) and relationships (9.2k) takes about 4 minutes; an incremental run after a
few API edits takes about a second.

`cipher-name-groups` holds one document per unresolved name group (the Resolve queue), precomputed
because grouping 38k groups at query time exceeds Elasticsearch's memory limits; `cipher-emails` one
per message (copies folded in, header slots nested) so email counts are distinct-message counts;
`cipher-chunks` is projected from Postgres `chunk` (text, embedding, the chunk's entities, its file's
labels and its email's parties), so `embed-text` writes chunks only to Postgres.

**Keeping both backends identical.** `backend/tests/test_read_model_contract.py`
(`CIPHER_READ_MODEL_CONTRACT=1`, live Postgres + Elasticsearch) syncs, then requires identical results
from both backends for every exact-result method (all list sorts and filters, the queues,
breakdowns). Getting there needed three alignments, now in both backends: `date_*` fields are
`date_nanos` (Postgres keeps microseconds), name sort keys and sample snippets use byte order
(`COLLATE "C"` in Postgres, as Elasticsearch keywords sort), and every list has an `id` tie-breaker.
Name search is compared by overlap only: Elasticsearch deliberately matches across scripts
("Николас Болтон" finds "Nicholas C. Bolton").

## 7. Status

Every repository has a read interface in `base/` and an Elasticsearch implementation, contract-tested
against Postgres (`backend/tests/test_read_model_contract.py`; set `CIPHER_READ_MODEL_DATASET` to pick
the dataset the newer cases sample, default `rag`). The only methods not served by Elasticsearch are
graph traversal (`neighbors`, `traverse`, `top_connections`): deliberately unsupported, put `graph` on
neo4j or postgres for them. `cipher datastores` prints the matrix.

Where the two backends would otherwise disagree, Postgres was made deterministic rather than
Elasticsearch approximate:

- every list has an `id` tie-breaker, and text sorts/`min()` use `COLLATE "C"` (byte order);
- `ILIKE` patterns escape `%`, `_` and `\` (`postgres/utils.py:contains_pattern`), matching
  Elasticsearch `wildcard` with `case_insensitive`;
- distinct counts use a paged `composite` aggregation (`read_model.distinct_count`), never
  `cardinality`, which estimates;
- dates under `min`/`max` aggregations are stored as microsecond longs (aggregations round dates
  to milliseconds); pg_trgm `similarity` is reimplemented exactly (`read_model.trigram_similarity`);
- assembly code shared by both backends lives in `base/` (`face_public`, `relationship_evidence`,
  `assemble_suggestions`, `merge_profiles`, `mapping_summary`, `ranked_options`, ...);
- the Postgres chunk browse no longer caps entity filters at 10,000 chunks, so its totals are exact.

**Vectors.** Every vector index is quantized and every similarity search is nearest-neighbour (kNN):
Elasticsearch BBQ (`bbq_hnsw`, rescored on the float vectors) and Postgres HNSW on
`binary_quantize(embedding)` (migration 0067, `postgres/vectors.py`: a Hamming shortlist re-ranked on
the float vectors). A search ranks the `window` nearest neighbours, then applies `min_similarity` and
its sort; totals count matches within the window. Recall vs speed is `DATASTORE__VECTORS__*`
(`cipher.datastores.vector_search`): `WINDOW` (1000), `IMAGE_OVERSAMPLE` / `FACE_OVERSAMPLE` (20),
`CHUNK_OVERSAMPLE` (10) for Postgres, `RESCORE_OVERSAMPLE` (3) for Elasticsearch. Measured recall@25
against exact search: images 0.985, faces 1.0; chunks recall@200 0.996 (78 ms). The two backends
return mostly the same neighbours, so their contract compares overlap and scores, not exact lists.

**Access** follows the `user` backend like every other read. API grants and revokes reach
Elasticsearch before the response returns (the `user_dataset_access` triggers mark the user and dataset
changed); a membership changed outside the API, such as by an entitlement sync, applies after the next
`cipher sync-search` (and the API's short membership cache, `ACCESS_CACHE_SECONDS`).

## 8. Risks

- **Read-after-write.** API writes project before responding; pipeline writes appear after the next
  `cipher sync-search`, so run it after pipeline steps.
- **Merge latency.** Cascades on large entities (see §6).
- **Drift between the two implementations.** Twenty-four repositories on two backends. The contract tests are
  what keep the responses identical; any method without one is not done.
- **Cluster requirements on the other network:** Elasticsearch 8.x or later (`script_score` vectors, `multi_terms`), `analysis-icu` and
  `analysis-smartcn` plugins.
