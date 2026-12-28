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
| `extract-text` | Full plain text written **once per distinct text** to `extracted_text.content` (id = the **text id**, sha256 of the content). Every copy holding it points there through `file.text_id`; its own headers stay on `file.metadata`. Nothing re-parses the file after this. |
| `embed-text` | Skips a text already embedded. Splits the text into chunks (fixed size, so boundaries are stable between runs), embeds each with `clir` (Jina, 1024-d), writes `chunk` rows. Finishes by anchoring any mention that has no `chunk_id` yet. |
| `extract-selectors`, `extract-entities` | Run once per text, not per copy. Write mentions with character offsets into the same text (header mentions stay per copy), then bisect each offset into its chunk (`spans_for_file`) and set `mention.chunk_id`. |
| `resolve-entities` | Links mentions to entities and builds the graph. Search doesn't need it (an unresolved mention still filters by type), but graph expansion does. |

### The `chunk` row

| Column | Notes |
|---|---|
| `id` | `chunk_id_for(text_id, chunk_index, start_offset)`: a hash, not random. Re-embedding with the same chunking updates rows in place, so `mention.chunk_id` survives. |
| `text_id` | the text the chunk is cut from. One set of chunks per text, however many copies or datasets hold it. |
| `dataset_ids`, `filetype_groups` | every dataset / filetype group holding a copy; `dataset_ids` is what access (row-level security) and the dataset filter read |
| copy fields | `sender_addresses`, `recipient_addresses`, `source_tags`, `message_states`, `date_content_min` / `date_content_max`: the union over the text's copies, so filters run on the chunk row without a join. `source_tags_all` / `message_states_all` hold what **every** copy has (for "exclude"). Kept current by `cipher_content_datasets()` when a copy arrives or goes. |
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
| dataset, file, `filetype_groups` / `filetypes` (any of: a group ticked whole, or single filetypes), tags, source tags, message states, dates | AND; dates and copy fields checked on one copy (below); single filetypes also resolve to a kept-text list, since chunk rows only carry groups |
| `entity_ids` | AND: the chunk mentions **all** of them |
| `entity_types`, `selector_types`, `selector_subtypes` | `entity_types` and `selector_types` any of both (a type ticked whole, or single selector kinds); `selector_subtypes` AND |
| `graph_expand` (seed entity, depth ≤ 3, min weight, relationship types) | AND: the chunk mentions **some** entity in the expansion |
| correspondence filters (`sent_from`, `sent_to`, `participants`) | AND, matched on the copies' header addresses |
| `mention_values` | file-level: files with a mention of that value, resolved or not |
| `has_attachments` (+ `attachment_filetype_groups` / `attachment_filetypes`, any of), `found_in` (any of `top_level`, `email_attachment`, `email_inline`, `archive_member`, `in_document`; image search too) | AND, on one copy; resolved to a short list of texts first, kept (with attachments, nested files) or dropped (without, top level), so the candidates and totals are exact |

An empty text query with filters is a **browse**: newest first, filtered by the graph.

**Results are texts, shown through one copy.** A result is a text; `copyCount` / `datasetCount` say how
many copies and datasets you can see hold it, and `fileId` is the copy shown (the one that matched the
filters, else the earliest you can see).

**Copy filters are exact.** The union fields on the chunk are a fast pre-filter only: "from Bob, to Alice"
must hold on **one** copy, so a text whose copies are Bob→John and Mary→Alice passes the pre-filter and is
then dropped. After ranking, the page's texts are checked against their real copies
(`correspondence.copy_conditions`); if more than half are dropped the pool is widened 4× once.

**Which vector path** (Postgres, `vector_search.py`): the filter's matching chunks are counted first.
At most `EXACT_SCAN_LIMIT` (20,000) → ranked exactly (recall 1.0); one dataset with
its own partial HNSW index (built by `embed-text` / `embed-images`, or `cipher vector-indexes`) → that index; otherwise the shared index with
iterative scan (`hnsw.iterative_scan`, `max_scan_tuples`). Elasticsearch filters during the graph walk
and needs none of this. Measured before the change (worst query, recall@50 vs exact): partial index
0.96, shared index on a broad filter 0.92, Elasticsearch at a 6% scope 0.98.

**Postgres** answers in one SQL statement. Keyword and semantic each take a candidate pool from their
index first (top 500), then the mention filters narrow that pool with `EXISTS` joins. When nothing
narrows first (browse), the mention filters are resolved to a chunk-id list from the mention indexes
before sorting. A correlated subquery over a whole dataset gets linearly slower as the dataset grows, so
it is never used without a narrowed pool. `search()` forces custom query plans
(`plan_cache_mode = force_custom_plan`): a reused generic plan made keyword search 8× slower.

**Elasticsearch** answers the same `RetrievalQuery` from `cipher-chunks`, a projection of `chunk` built
by `cipher sync-search`. The projection puts on each chunk what the filters read (its mentions' entity
ids and types, `dataset_ids`, the copy fields above), so every filter is a term filter.
Graph expansion and `mention_values` are file-level and resolved from `cipher-mentions`. Chunks are
written only to Postgres; there is one write path.

### What happens when…

| Event | Effect |
|---|---|
| A copy of a known text arrives (any dataset) | nothing is extracted, embedded or NER'd again: the copy points at the text, its dataset joins `dataset_ids` on the text, chunks and text mentions, and the chunks' copy fields are refreshed. Only its own header mentions are written. |
| A dataset is deleted | rows only it held go; elsewhere its id is removed from `dataset_ids` (`cipher_dataset_detach`) |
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

**With no query** the page is one centred box, with your saved and recent searches under it. What a dataset *contains* is on its own page
(`/datasets/[id]`), not here. **With a query**, one call runs every lane in parallel under a time budget;
a rules router orders them per query (§6), so the page differs by query type without an LLM in the way.

The type pages (`/images`, `/entities`, `/events`, `/search/text`, …) stay. **See all →** opens one with
the same query, filters and every selected dataset (`handoff.ts`, so the query stays out of the URL).
File names and Places have no page that takes a query, so **Show all** lists the rest in place.
Clicking a result opens that exact thing: a file, entity, image, event (`/events?eventId=`) or place
(`/locations?locationId=`). Every query and every filter added from the page is a **search record** (§8)
with an opaque id (`/search/[searchId]`), which gives Back/forward and a breadcrumb trail.

**Dataset overview** (`features/datasets/components/dataset-overview.tsx`, on the dataset page) reads only
the precomputed **dataset profile** (§7): content-date timeline, key people and organizations,
identifiers, places, who emails whom, an image sample. A bar, a file count or a sender → recipient pair
opens text search with exactly that filter.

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

**Files mentioning** on an entity, or a date bar, adds a filter chip; chips AND together. A lane that can't
apply an active filter is left out instead of showing unfiltered results (`lanes_applying`): entity filters
keep Text; dates keep Text, Images and Events; file types keep Text and File names (plus Images and Faces
for `image`). Each added filter is a new search record, so Back removes the last filter.

**Ctrl/⌘+K** opens a quick-search palette: "Search everything for …", recent searches and pages. It
filters locally while typing and only searches on Enter.

## 5. API

```
POST /search/overview                     { query, datasetIds, filters, parentId } → records it; { searchId, layout, lanes…, trail }
POST /search/history/{searchId}/overview  re-run a stored search (Back, reload) without recording it again
GET  /search/history/{searchId}/files|places  more of those two sections (limit, offset)
POST /search/history/{searchId}/assist    AI answer / suggested narrower search for a question
GET  /search/history[/{searchId}]         your recent searches / one stored request (owner or admin, else 404)
GET  /datasets/profile?datasetIds=…       merged dataset profile (dataset overview)
GET  /datasets/profile/brief              AI summary + starting searches
```

**Execution.** Text, images and the name lanes run concurrently, one database session for each of the three (names use the request's), each lane under
`SEARCH__LANE_BUDGET_MS` (1000 ms); a lane that misses it returns `status: "timeout"` and the page shows
a See all link. Query embeddings are computed once per model (text and CLIP concurrently) and cached per
`(model, query)`. Every lane is access-scoped like its type page. A page uses up to 3 connections at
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

**The box also takes files and questions.** "+" finds similar images or a person by their face, or opens Chat with a
file attached; a dropped or pasted file does the same (a photo asks which). "Ask AI" starts a new chat with what is
typed, in the selected datasets.

**The entity and event lanes are their pages' searches** (`list_entities` by mentions, `list_events` by date, in
the selected datasets), so a preview is the top of what "See all" opens. A lane never ranks on its own: to change
what comes first, change the page's search.

**A query that names a person gets no Images lane.** CLIP can't know who "greg" is, so it returns photos
that merely look like the word; the Faces lane answers instead, with that person's recognized faces. A full
name counts for anyone; a first name alone only for a verified person (`names_person`).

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

It also stores the search page's filter counts (`search_facets`: from-the-data tags, message states, file
types, attachment types, entity types, languages), which take seconds to count on a large dataset. The
filter menus read them while no pipeline step has run on the dataset since the profile; otherwise they
count live. Analyst edits show at the next profile, and several datasets' counts sum (a text two of them
hold counts twice).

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
- Typing a new query starts a new trail; only narrowing (a filter, a suggestion) sets `parent_id`.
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
