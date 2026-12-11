# Search

How a file becomes searchable, how a search runs, and the `/search` page built on it. Keyword, semantic
and hybrid ranking compose with entity and graph filters in one query. Which store answers is
[datastores.md](datastores.md); the chat assistant that searches for you is [chat-agent.md](chat-agent.md).

**In one line:** a file's text is extracted once, split into **chunks**, each chunk embedded and stored in
Postgres `chunk`; every **mention** records the chunk it falls in, so "passages that mention X (or anyone
X emails)" is a join, not a separate index. `/search` runs every lane (entities, text, images, faces,
events, places, files) over that in parallel.

---

## 1. From file to searchable chunk

```mermaid
flowchart LR
  A[file] --> B[extract-text<br/>extracted_text.content]
  B --> C[embed-text<br/>chunk + embedding]
  B --> D[extract-selectors / extract-entities<br/>mention + offsets]
  C --> E[mention.chunk_id]
  D --> E
  D --> F[resolve-entities<br/>entity graph]
  C & E & F --> G{search}
```

| Step | What happens |
|---|---|
| `extract-text` | Full plain text written **once** per file content to `extracted_text.content`. Nothing re-parses the file after this. |
| `embed-text` | Splits the text into chunks (fixed size, so boundaries are stable between runs), embeds each with `clir` (Jina, 1024-d), writes `chunk` rows. Finishes by anchoring any mention that has no `chunk_id` yet. |
| `extract-selectors`, `extract-entities` | Write mentions with character offsets into the same text, then bisect each offset into its chunk (`spans_for_file`) and set `mention.chunk_id`. |
| `resolve-entities` | Links mentions to entities and builds the graph. Search doesn't need it (an unresolved mention still filters by type), but graph expansion does. |

### The `chunk` row

| Column | Notes |
|---|---|
| `id` | `chunk_id_for(dataset_id, sha256, chunk_index, start_offset)`: a hash, not random. Re-embedding with the same chunking updates rows in place, so `mention.chunk_id` survives. |
| `file_id`, `duplicate_file_ids` | Content-identical files in a dataset **share** rows: a new copy is appended to `duplicate_file_ids`, never re-chunked or re-embedded. |
| `text`, `start_offset`, `end_offset` | the slice and where it sits in `extracted_text.content` |
| `embedding` | `vector(1024)`, HNSW over `binary_quantize(embedding)` (Hamming shortlist, re-ranked on the floats) |
| `text_tsv` | only for the `core` keyword ranker |
| `date_content` | email `date_sent`, else the document's authored date (what date filters and browse order use) |
| `is_summary`, `generated_by` | an AI summary chunk (`cipher summarize`); never part of the file's text |
| `language` | best-effort, for display and filtering only; search never depends on it |

## 2. How a search runs

`ChunkRetrievalRepository.search(RetrievalQuery)` returns results **grouped by file**: the best chunk
per file, a match count, pagination by file.

| Part of the query | Combined by |
|---|---|
| `mode`: `keyword`, `semantic` or `hybrid` (RRF of the two orderings) | scoring |
| dataset, file, `filetype_group`, tags, source tags, message states, dates | AND |
| `entity_ids` | AND: the chunk mentions **all** of them |
| `entity_types`, `selector_types`, `selector_subtypes` | AND across groups, OR within each |
| `graph_expand` (seed entity, depth ≤ 3, min weight, relationship types) | AND: the chunk mentions **some** entity in the expansion |
| correspondence filters (`sent_from`, `sent_to`, `participants`) | AND, matched on email header mentions |
| `mention_values` | file-level: files with a mention of that value, resolved or not |

An empty text query with filters is a **browse**: newest first, filtered by the graph.

**Postgres** answers in one SQL statement. Keyword and semantic each take a candidate pool from their
index first (top 500), then the mention filters narrow that pool with `EXISTS` joins. When nothing
narrows first (browse), the mention filters are resolved to a chunk-id list from the mention indexes
before sorting. A correlated subquery over a whole dataset gets linearly slower as the dataset grows, so
it is never used without a narrowed pool. `search()` forces custom query plans
(`plan_cache_mode = force_custom_plan`): a reused generic plan made keyword search 8× slower.

**Elasticsearch** answers the same `RetrievalQuery` from `cipher-chunks`, a projection of `chunk` built
by `cipher sync-search`. The projection puts on each chunk what the filters read (its mentions' entity
ids and types, its file's tags, its email's parties, `date_content`), so every filter is a term filter.
Graph expansion and `mention_values` are file-level and resolved from `cipher-mentions`. Chunks are
written only to Postgres; there is one write path.

### What happens when…

| Event | Effect |
|---|---|
| A content-identical file arrives | its id is added to the existing chunks' `duplicate_file_ids`; its mentions resolve to the shared rows |
| A file is re-embedded, same chunking | same ids, rows updated |
| Chunking changes | old rows deleted, new ones written, mentions re-pointed |
| `reset-entities` | mentions (and their `chunk_id`s) go; chunks stay, so text search still works |
| The text is corrected | chunks keep their ids and embeddings with shifted offsets ([pipeline.md](pipeline.md) §6) |

## 3. Keyword rankers and Postgres extensions

The corpus is mostly one language per document across many scripts (ru, uk, en, zh, ar, fa, …), so the
keyword index uses **one script-agnostic tokenizer** for the whole column. No language detection needed.

| `RETRIEVAL__TEXT_RANKER` | Index on `chunk.text` | Script-agnostic | Needs |
|---|---|---|---|
| **`pg_search`** (default) | BM25 (ParadeDB / Tantivy), ICU tokenizer | yes | ParadeDB image, or the pg_search package |
| `pgroonga` | PGroonga | yes | `pgroonga` package |
| `bigm` | `pg_bigm` GIN (weak ranking) | yes | `pg_bigm` package |
| `core` | `tsvector` GIN on `text_tsv` | no (CJK falls back to `simple`) | nothing |

A ranker whose extension isn't installed **downgrades one rung** at a time
(`pg_search` → `pgroonga` → `bigm` → `core`), logged once. Below `pg_search`, startup backfills
`text_tsv` for chunks embedded while `pg_search` was in use.

Always required: `vector` (pgvector), `pg_trgm` (name matching), `postgis` (locations), `unaccent`. They
are created at startup and by `cipher create-tables`. The dev image `paradedb/paradedb` (PG 18) has all
of them. For an offline RHEL/Rocky install, use the RPMs and steps in
[`assets/README.md`](../../assets/README.md).

**Check what's running:** the startup log prints the backend per repository and
`chunk search text_ranker=…`; `GET /api/search/config` returns the configured and **effective** ranker
and the installed extensions; `cipher datastores` prints the backend matrix.

---

## 4. The search page

| With no query: **briefing** | With a query: **results** |
|---|---|
| What the selected datasets contain: composition, content-date timeline, key people and organizations, correspondents, places, an image sample, an AI summary with suggested starting searches. Click anything to add it as a filter. | One call runs every lane in parallel under a time budget; a rules router orders them per query (§6), so the page differs by query type without an LLM in the way. |

The type pages (`/images`, `/entities`, `/events`, `/search/text`, …) stay; lanes link to them with
**See all →**. Every query and every filter added from the page is a **search record** (§8) with an opaque
id (`/search/[searchId]`), which gives Back/forward and a breadcrumb trail without query text in the URL.

**Briefing** reads only the precomputed **dataset profile** (§7), so it loads in milliseconds at any size.

**Results**, default lane order (strongest promoted, empty lanes hidden):

| Lane | Source |
|---|---|
| Entity panel | entity name trigram, or an exact selector lookup |
| Text | `ChunkRetrievalRepository` hybrid, top 5 files with highlighted snippets |
| Images | CLIP text → image |
| Faces | faces of name-matched persons |
| Events, places, files | trigram on `event.title`, `location.name`, `file.filename` |

Each lane also reports its **shape** over its candidate pool (≤ 500, labelled "in top 500"): a
content-date histogram and a `filetype_group` mix. Totals are capped ("500+"); nothing runs an exact
`count(*)`.

Clicking something on the page (an entity, a date bar, a file type) adds a filter chip; chips AND
together across every lane. Each added filter is a new search record, so Back removes the last filter.

**Ctrl/⌘+K** opens a quick-search palette: "Search everything for …", recent searches and pages. It
filters locally while typing and only searches on Enter.

## 5. API

```
POST /search/overview                     { query, datasetIds, filters, parentId } → records it; { searchId, layout, lanes…, trail }
POST /search/history/{searchId}/overview  re-run a stored search (Back, reload) without recording it again
POST /search/history/{searchId}/assist    AI answer / suggested narrower search for a question
GET  /search/history[/{searchId}]         your recent searches / one stored request (owner or admin, else 404)
GET  /datasets/profile?datasetIds=…       merged dataset profile (briefing)
GET  /datasets/profile/brief              AI summary + starting searches
```

**Execution.** Lanes run concurrently, one database session each, each under
`SEARCH__LANE_BUDGET_MS` (1000 ms); a lane that misses it returns `status: "timeout"` and the page shows
a See all link. Query embeddings are computed once per model (text and CLIP concurrently) and cached per
`(model, query)`. Every lane is access-scoped like its type page. A page uses up to 7 connections at
once, so size the pool for that.

## 6. Routing

**Rules router** (in the request, < 5 ms), on the query and the lanes' own results:

| Signal | Effect |
|---|---|
| query parses as a selector (email, phone, URL, handle) | exact selector lookup; entity panel leads |
| top entity trigram ≥ 0.6 | entity panel leads |
| `photos / pictures / images of …` | images lead; CLIP gets the rest of the query |
| who / what / when / where / why / how, or ends in `?` | reserve the AI answer slot |
| otherwise | lanes ordered by their top hit's score relative to the lane's own distribution |

**AI layer** (after paint, never blocking results): for a question, the backend's default LLM answers
from the top 8 passages with `[n]` citations and may suggest a narrower search, cached on the search
record. Dates, file types and the topic are read by rules (`read_query_filters`), not the model; a name
the model suggests must appear in the typed query. Suggestions are shown as chips and never applied by
themselves. **Continue in chat** seeds a conversation with the question, answer and sources.

CLIP similarity isn't relevance ("invoice" 0.29 vs "photos of the beach" 0.277 on `rag`), so images
lead only for an image query and otherwise sit last as a "visually related" strip.

## 7. Dataset profile

`dataset_profile`, one row per dataset, computed by `cipher profile-dataset` (full recompute; 5 s on
`rag`, 19 s on 305k files; also proposed as a follow-up step after a pipeline run). It holds file and
chunk counts, `filetype_group` and language mix, a monthly **content-date** histogram, top people and
organizations, top selectors and places (separate lists so identifiers never crowd out people), top
correspondents, an image sample spread over CLIP space, and the cached AI brief. It is dataset content,
so it is access-gated. Several datasets merge in the API (counts sum, top lists merge over each one's top
200).

**Salience, not frequency.** Counted over raw files, bulk mail dominates "key people" (Medium, Quora,
Google). So people and organizations are counted over **non-bulk files only**: files without
`promotions` / `updates` / `social` / `forums` source tags or the `spam` state. A dataset with no source
categories falls back to all files. Unresolved spellings ("Greg", "Greg W") appear as separate rows,
which is a resolution backlog linked to the Resolve tab, not merged here.

## 8. Search records

`search`: `id` (opaque, `s_…`), `user_id` (from the session), `query`, `dataset_ids`, `filters`,
`parent_id` (the search this one narrowed, for breadcrumbs), `fingerprint`, cached AI output, run count,
dates, and `date_saved` / `name` for a saved search.

- **Results are never stored.** Opening a search re-runs it with the viewer's current access. That keeps
  the table small and avoids a second, unprotected copy of dataset content.
- Re-running the same question upserts on `fingerprint`, so the table grows with distinct questions,
  not page loads.
- Private to its owner (admins can read it); an id is not a sharing mechanism.
- Unsaved searches are pruned after `SEARCH__HISTORY_RETENTION_DAYS` (14) by `cipher prune-search-history`;
  saved ones are kept.

**Scroll memory**: `useRememberedScroll(searchId)` saves and restores the results' scroll position per
search (the app scrolls inside the layout's `[data-page-scroll]` element, which browser restoration
doesn't cover).

---

## 9. Configuration

| Setting | Default | Meaning |
|---|---|---|
| `DATASTORE__OVERRIDES='{"chunk_retrieval": "elasticsearch"}'` | postgres | which store answers chunk search |
| `RETRIEVAL__TEXT_RANKER` | `pg_search` | keyword ranker (Postgres only) |
| `RETRIEVAL__GRAPH_EXPAND_ENTITY_CAP` | 10,000 | maximum entities a graph expansion may reach |
| `DATASTORE__VECTORS__WINDOW` / `__CHUNK_OVERSAMPLE` | 1000 / 10 | vector recall vs speed ([datastores.md](datastores.md) §3) |
| `SEARCH__LANE_BUDGET_MS` | 1000 | per-lane time budget on the search page |
| `SEARCH__HISTORY_RETENTION_DAYS` | 14 | unsaved search records kept this long |

Switching the chunk backend needs no re-embed: run `cipher sync-search` and change the override.

## 10. Numbers

**Text search**, Postgres, warm, measured 2026-10-03:

| Query | `rag` (137k chunks) | 875k chunks, 55 datasets |
|---|---|---|
| BM25 top 500 / HNSW top 500 | ~17 ms each | — |
| Full search, keyword, one dataset | 80–140 ms | p95 ~220–410 ms |
| Browse + entity filter | 80–110 ms | — |
| Semantic, filtered to a small dataset | — | 44–55 ms p50 |

Vector recall against exact search: chunks recall@200 0.996 (78 ms).

**The search page**, measured 2026-10-03 on 875k chunks, 351k files, 6.5M mentions, 55 datasets
(`scripts/benchmarks/make_scale_bench.py`, `scripts/benchmarks/bench_global_search.py`).

| Scope | Database only, page p50 / p95 | Through the API, page p50 / p95 |
|---|---|---|
| `rag` (30k files) | 258 / 444 ms | 408 / 670 ms |
| one small dataset (300 files) | 130 / 200 ms | 356 / 675 ms |
| 305k-file dataset | 189 / 248 ms | 371 / 537 ms |
| all datasets | 137 / 202 ms | 348 / 397 ms |

Re-running a search hits the embedding cache: ~150 ms. The largest remaining cost is query embedding
on the CPU (~150–200 ms of the text lane); the API is CPU-only by design. Keyword cost still follows how
common a term is across **all** datasets (below).

**What still grows with corpus size:** BM25 walks every corpus-wide posting of a term before the
dataset filter applies (~100 ms for a common word even inside a 300-file dataset). Fixes, in order:
index `dataset_id` as a keyword field inside the BM25 index; then
[partitioning](proposals/dataset-partitioning.md).

## 11. Where to change things

| To change… | Edit |
|---|---|
| chunk size / splitting | `embed_text.py` |
| what's stored per chunk | `chunk` table + `TextChunk` schema + `embed_text._build_chunk` |
| the deterministic id | `chunk_id_for` in `cipher/schemas/content/search.py` |
| how a mention picks its chunk | the bisect in `extract_selectors.py` / `extract_entities.py` |
| query / ranking | `PostgresChunkRetrievalRepository.search` and `ElasticsearchChunkRetrievalRepository` (keep both in step; the contract test compares them) |
| query fields | `RetrievalQuery` in `cipher/schemas/content/search.py` |

## 12. Not built

Alerts on saved searches, sharing, and the per-user page ideas are in
[proposals/my-workspace-ideas.md](proposals/my-workspace-ideas.md). Open questions: whether the
bulk-category list (tuned on Gmail) holds for other mail; whether a faces lane is worth it for text
queries; exact facet counts from ParadeDB aggregates instead of "in top 500".
