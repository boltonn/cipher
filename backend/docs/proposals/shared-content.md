# Shared content: process each text once, find it anywhere

**Proposal, 2026-12-16. Built 2026-12-16 (§10, migration `0105_shared_content`, applied to dev; `rag` rebuilt on it). Integration: [integration/shared-content.md](../integration/shared-content.md). Open: the Postgres vs Elasticsearch benchmark (§6).** Supersedes the scheme in
[dataset-partitioning.md](dataset-partitioning.md) for `chunk` and `image` (see §6.6).

The same file can be found many times, in one dataset and across datasets. Different files can
also hold the same text, such as two copies of one email whose headers differ. Today most
analytics run once per **file**, and their outputs are stored once per file or per dataset. This
proposal keys every analytic on the input it actually reads: the **bytes** (`sha256`) or the
**text** (`text_id`). It stores each output once, with `dataset_ids` saying who can see it.
Evidence (mentions, faces) inherits the datasets of the content it was found in. Only what is
really per copy (where a file was found, its headers) or per dataset (name groups, table mappings,
the dataset profile) stays per copy or per dataset.

---

## 1. What the dev data says (measured 2026-12-16)

| | rows | distinct | redundant |
|---|---|---|---|
| files (all datasets) | 550,668 | ~549,250 sha256 (rag: 1.4k copies, images 22%) | <1% |
| files whose sha256 is in 2+ datasets | | 8 sha256 | ~0% |
| `extracted_text` | 501,958 | 263,791 distinct `content` | **47%** |
| email bodies | 471,605 | 238,310 distinct bodies (471,605 distinct `meaningful_hash`) | **49%** |
| `chunk` | 1,214,262 | 663,977 distinct `text` | **45%** |
| `mention` | 17,092,324 | 11,174,902 distinct (sha256, offsets, extractor) | ≥35% |

Table sizes: `chunk` 40 GB, `mention` 17 GB, `extracted_text` 1.4 GB, `file` 1 GB, `image` 9 MB.

What the numbers mean:

- **Deduplicating by file hash alone saves almost nothing here.** Enron's 517k files have 517k
  sha256s: each copy of a message is a different file (different folder, different
  `X-Folder` header). Images are the exception, and they are already content-keyed.
- **Deduplicating by text saves about half** of the text, chunks, embeddings, NER, selectors,
  signatures and language detection. Every Enron email has its own Message-ID, so
  `meaningful_hash` doesn't group these copies. Their bodies are identical, though, because an
  email's extracted text is its body only (`extract_emails.py`, `content = html_to_text(...) or plain`).
- Cross-dataset overlap is tiny in the dev data but common in real work: overlapping custodians,
  and the same phone or mailbox imaged twice. The design must handle it, but it is not where the
  dev-data savings come from.

So the key that matters most is **`text_id`**, not `sha256`.

---

## 2. Four levels

| Level | Key | Holds | Belongs to |
|---|---|---|---|
| **copy** (`file`) | `file.id` | where it was found: `dataset_id`, `path`, `parent_id`, `source_tags`, `message_states`, and the email headers / document metadata of this copy | one dataset (scalar `dataset_id`) |
| **bytes** | `sha256` | `image`, `face`, OCR and parse outputs, `table_sheets`, `identity_document` reading | every dataset holding a copy (`dataset_ids`) |
| **text** | `text_id` = sha256 of the extracted `content` when first stored | `content`, `layout`, `quoted_blocks`, corrections, chunks + embeddings, translations, NER spans, summary | every dataset holding a copy (`dataset_ids`) |
| **evidence** | own ids | mentions, faces | the content's `dataset_ids` |
| **knowledge** | own ids | entities, relationships, events | their own `dataset_ids` (as today) |

`file` gains `text_id` (null for files with no text). An email's per-copy metadata (from, to,
date sent, Received, folder, `meaningful_hash`) moves off `extracted_text.metadata` onto the file,
because it differs between copies. The text keeps only what is derived from the text itself.

`text_id` is assigned once and never recomputed. An analyst's OCR correction changes `content` in
place (`is_content_corrected`, as today), and the id stays stable so mentions and chunks keep
their anchor.

`extracted_text` becomes the text table: one row per `text_id`, not per file. Renaming it to
`text` is optional; the glossary term **extracted text** stays.

---

## 3. What each analytic is keyed on

The rule: **an analytic is keyed on the text (or bytes) only if that is its only input.**

| Key | Analytics |
|---|---|
| `sha256` (bytes) | filetype, archive extraction, document parse, OCR, image embed, faces (detect, embed, quality), plates, EXIF, image size, table profiling, identity-document reading |
| `text_id` | language detection, chunk + embed, summary, NER (`nerd`), selector regex, signature-block detection, quoted-block detection, translation (already per segment text) |
| copy / message (`file`, `meaningful_hash`) | email-header mentions, signature **owner** (needs the sender), LLM events from email (reads date sent and participants), `source_tags`, `message_states` |
| dataset | entity evidence counts, name groups, table mappings, graph analytics, dataset profile |

Three analytics read more than their text today and must be split:

1. **Entity extraction masks quoted copies the dataset holds** (`quoted_copies.py`), so its input
   depends on the dataset. Change: run NER once on the whole text, and drop spans inside masked
   quoted blocks when writing that dataset's mentions. The mask becomes a filter, not an input.
2. **Signatures**: finding the block is per text; deciding whose signature it is uses the
   sender, so that part is per copy.
3. **LLM events from email** read `date_sent` (for relative dates) and participants, so they run
   per message (`meaningful_hash`), not per text.

Work queues (`enrichment`, and the per-analytic SQS queues in `scale-architecture.md`) carry the
content key. Before running, a step checks whether output for that key already exists, so a
second copy costs one indexed lookup, not a model call. This replaces the ad-hoc
`_find_extracted_duplicate` / `_find_embedded_duplicate` copying in `extract_documents.py` and
`embed_text.py`. That copying also only finds duplicates by sha256, so it misses every Enron copy.

---

## 4. Where `dataset_ids` goes, and where it doesn't

| Table | Today | Proposed |
|---|---|---|
| `entity`, `entity_relationship`, `event`, `translation` | `dataset_ids` | unchanged |
| `extracted_text` (text) | per file, via `file_id` | **`dataset_ids`**, one row per `text_id` |
| `chunk` | `dataset_id` + `duplicate_file_ids` (shared within a dataset only) | **`dataset_ids`**, keyed by `text_id`; `file_id` and `duplicate_file_ids` dropped |
| `image` | no datasets; scoped by `EXISTS (file ...)` | **`dataset_ids`** |
| `face` | via image | **`dataset_ids`** = its image's (face kNN filters on-row); assigning a face to a person does **not** change the person's datasets |
| `identity_document` | `dataset_id` + `sha256` | **`dataset_ids`**, one row per (sha256, page) |
| `file` | `dataset_id` | unchanged: a copy is found in one place |
| `mention` | `dataset_id`, anchored on `file_id` | **`dataset_ids`** = its record's (the text's, or the copy's for header mentions), anchored on **`text_id`**: one row per span |
| `entity_evidence`, `table_mapping`, name groups | `dataset_id` | unchanged |

**Evidence inherits its record's datasets.** A mention or face is model output about one piece of
content, so it is visible wherever that content is: one mention row per span, one face row per
detection, whatever the number of copies or datasets. This replaces the rule that knowledge crosses
datasets only at a merge (`access-control.md` §2): identical content in two datasets is itself
evidence that both mention the same thing. Within a dataset, copies no longer multiply mentions
(the "rag email_headers 3.5x duplicated" problem disappears).

What follows from it:

- **One entity link per mention.** Resolving a mention adds its `dataset_ids` to the entity (today's
  `cipher_mention_dataset_ids` trigger, kept). Entities therefore span datasets. Anyone who can see
  the entity sees its summary: display name, aliases, type and tags. Only the evidence (mentions,
  faces, documents) is gated by the datasets of the content it came from. Faces don't add their
  datasets to the person.
- **Resolution scope** (§4.1).
- **Evidence the viewer can't see shows as a restricted card** on person/entity pages (§5).
- **Counts per dataset** (`entity_evidence`) unnest `dataset_ids`.

### 4.1 Resolution scope

Candidates come from `resolvable_in`, a `dataset_ids` filter on top of the name-key lookup
(`entity.py`, `entity_name_key.py`). Two kinds of link cross datasets for different reasons:

| Link | Scope | Why |
|---|---|---|
| Same span in shared content | automatic (the mention *is* in both datasets) | one row, one entity |
| Same normalized selector (email, phone, passport number) | **across all datasets** | exact key, unique lookup; no ambiguity, no extra cost |
| Name match (Fellegi-Sunter score) | **within any of the mention's datasets** (plus open decks): auto-resolve and auto-merge as today | dataset-local context (co-correspondents, shared selectors) is what makes a name score trustworthy |
| Name match to an entity only in other datasets | **suggested, never automatic**: the Resolve tab lists it as "possible same as" | |

Why name matching stays within a dataset (decided 2026-12-16):

- **A name's meaning depends on the dataset.** "G Wexley" is safely Greg Wexley when no other Wexley in
  the dataset starts with G. In another dataset it may not be, and the more datasets a name is
  matched against, the more unrelated proposals it collects.
- **No order dependence.** Automatic merges across datasets would depend on which dataset was
  loaded first, which breaks order-independence.
- **No unreviewed folding.** A new dataset never folds its names into another team's verified
  entities.
- **Speed is not the reason.** Candidates come through the name-key index either way, and the
  neighbour sample (50) bounds the scoring.

Crossing datasets is a person's merge, or an exact selector or shared content (table above).
Cross-dataset suggestions follow the same caution: a full name, never an initial or a nickname
alone, so they don't grow into noise as datasets are added.

**Keeping `dataset_ids` current.** `file` rows are the source of truth; `dataset_ids` on content
is derived from them.

- The step that creates a content row writes its full list from the files it is processing.
- Ingest that finds an existing `sha256` / `text_id` extends the lists **set-wise, once per
  batch**. Never use a per-row trigger on `file`: a 517k-file ingest would fire 517k updates.
- Deleting a dataset removes its id (extend `cipher_dataset_detach`). Content left in no dataset
  is deleted, which is also how storage gets reclaimed.

**Write the list when the row is created.** Updating `dataset_ids` on a row with HNSW, GIN and
BM25 indexes re-inserts it into all of them: **1.3 ms a row** (5,000 rows in 6.5 s) against
0.04 ms without those indexes (measured). A content row's datasets change only when another
dataset brings the same content, or a dataset is deleted. Chunks are created at embed time with
their full list. A large overlap (1M chunks ≈ 20 min) or a dataset deletion runs as a background
job in batches, never inside a request.

---

## 5. Access control

Rule unchanged: you see content if you're a member of any dataset in its `dataset_ids`.

- **Row-level security on content lookups**: `extracted_text`, `image`, `face`,
  `identity_document`, and `file` (scalar). These are point and list lookups, where RLS is cheap
  and no route can forget it.
- **`chunk` gets RLS too.** The concern that left it out (pg_search losing its fast top-N plan)
  doesn't hold: measured, both keyword and vector search keep their plans under the policy (§6.3).
  The repository still writes the explicit dataset predicates, since they are what pick a
  partial index and filter inside the BM25 index; RLS is the guarantee.
- **Leak paths to close.** `chunk.duplicate_file_ids` lists files in other datasets, so it is
  dropped. A text's copies are always `file JOIN ... WHERE file.text_id = :t`, filtered by scope.
  "Same message as N other copies" and "in N files" count only copies the viewer can see.
- **Corrections to shared content are shared.** An OCR text fix, a mention-span fix, a
  translation fix, a content tag or an identity-document field applies to every dataset holding
  that text or those bytes. A correction says the model output was wrong, not a judgement call,
  so it is never per dataset. This is already the rule for OCR corrections ("every same-hash copy")
  and translations. Any member of a dataset holding the content may correct it.
- **Restricted evidence.** A person or entity page lists evidence (faces, mentions, documents)
  from content the viewer can't see as a restricted card: "You need access to one of: <datasets>".
  Only **discoverable** datasets are named (`dataset.is_discoverable`); others read "a dataset you
  can't see". The page queries evidence without RLS for counts and dataset ids only, never content.

---

## 6. Search and filtered kNN

Measured 2026-12-16 on the dev DB (pgvector 0.8.1, pg_search 0.21.4, Postgres 18). Every query took
2,000 candidates (the minimum pool 500 × oversample 4) and re-ranked the top 50; recall is against an
exact scan of the same scope. The array and RLS tests ran on a 305k-row copy (all of rag, 20% of
Enron) in a throwaway `probe` schema, since dropped.

### 6.1 What happens today

HNSW applies the `WHERE` clause **after** the index returns a row; `hnsw.iterative_scan =
relaxed_order` keeps walking the graph until `LIMIT` is met.

| Scope (share of `chunk`) | Plan Postgres picked | Median | Recall median (worst) |
|---|---|---|---|
| translation-eval, My Mobile Images, rtl-real (≤0.1%) | **exact**: rows via `ix_chunk_dataset_id`, sorted | 2–19 ms | 1.00 (1.00) |
| rag (6%) | shared HNSW + filter | 82–155 ms | 1.00 (**0.06**) |
| enron (94%) | shared HNSW + filter | 218–577 ms | 0.98 |
| exact scan, for comparison | | rag 430 ms, enron 10 s | 1.00 |

- **Small scopes are already exact.** The planner switches by itself when the row estimate is small.
  Raising `hnsw.max_scan_tuples` (20k → 200k) changed nothing.
- **Mid-share scopes are the problem**, and it's an existing one. When a query's nearest neighbours
  are mostly outside the scope (a query about a topic rag barely covers), the graph walk returns
  2,000 in-scope rows that are not the nearest ones. In the worst case 3 of the true top 50 come
  back, with no error. Over 30 queries rag's median recall was 1.0, but the worst was 0.06.
- Image search filters through a correlated `EXISTS (SELECT 1 FROM file ...)` per candidate
  (`image.py:157`). With `image.dataset_ids` it becomes an on-row check.

### 6.2 Plan by scope size

| Scope | Plan | Measured (305k copy, rag = 25%) |
|---|---|---|
| small (planner estimates few rows) | exact, chosen by the planner; a `dataset_ids &&` filter gets a GIN bitmap scan | rtl 18 ms, recall 1.00 |
| one dataset with a **partial HNSW index** (`WHERE dataset_ids @> '{<id>}'`) | that index; the query must repeat the literal predicate | rag **53 ms, recall 1.00 (worst 0.96)** |
| same dataset through the shared index | shared HNSW + filter | rag 65 ms, recall 0.84 (**worst 0.08**) |
| broad | shared HNSW + filter | enron 60 ms, recall 1.00 (worst 0.92) |

- **Partial indexes for every dataset above the exact-path size** (a few thousand chunks), built by a
  maintenance command when a dataset crosses it. Build cost: 16 s and 30 MB for rag's 76k chunks;
  the shared index over 305k took 92 s. A chunk in two datasets sits in both indexes; only the index
  is duplicated.
- **The planner only uses a partial index for a literal `dataset_ids @> '{<id>}'`.** Neither `&&`
  with several ids nor the RLS policy's `cipher_scope()` implies it (both went to the shared index).
  A multi-dataset search runs one query per dataset, each on its own index, combined with
  `UNION ALL`, then re-ranks. `plan_cache_mode = force_custom_plan` (already set) keeps predicates
  literal.
- **Broad searches** (most of the table, or many small datasets together) use the shared index.

Lucene/Elasticsearch apply a filter during the graph walk and switch to exact search when it matches
few documents. On the Elasticsearch retrieval backend, `dataset_ids` is just a `keyword` filter.

### 6.3 Keyword search

pg_search keeps its fast top-N plan (`TopNScanExecState`) with every form of the filter (305k copy,
"meeting", top 500):

| Filter | Time |
|---|---|
| `dataset_id = ...` (today) | 23 ms |
| `dataset_ids && ...` (checked on the row) | 38 ms |
| under RLS only | 45 ms |
| under RLS **plus** `dataset_ids` as a keyword field in the BM25 index (`paradedb.term`) | **4 ms** |

So `dataset_ids` goes into the BM25 index as a keyword field, and the repository adds the
in-index term alongside RLS.

### 6.4 Metadata filters

- **Filters on the content itself** (`filetype_group`, `language`, `is_summary`, content date):
  columns on `chunk`, checked on the row like `dataset_ids`.
- **Entity and mention filters**: already resolved to chunk ids. Reuse that list for kNN; a short
  list is an exact scan.
- **Copy-level filters on shared chunks** (`source_tags`, `message_states`, folder, a copy's own
  dates) mean "some copy you can see matches". Apply them in Stage B (the join to `file` on the
  shortlist). An exclude filter ("hide spam") drops a text only if **every** visible copy
  matches. `chunk.date_content` keeps the earliest copy's date for ordering and range pre-filters.
- **Correspondence filters** (`sent_from`, `sent_to`, `participants`, sent dates) are copy-level:
  header mentions stay per copy (`file_id`, the copy's dataset). They resolve to a list of text ids
  through the visible copies (`file JOIN mention ON m.file_id = f.id`) and filter the candidate stage
  as `c.text_id = ANY(:texts)`, as file lists do today. All of one request's copy-level conditions
  must hold on the **same** copy, so a sender/recipient union is never denormalized onto the chunk
  or the Elasticsearch document (Alice→Bob plus Bob→Alice would match "from Alice to Alice").
  Date filters resolve through copies too; `chunk.date_content` is only for ordering.
- **Shown copy**: the earliest visible copy that passes the copy-level filters, so a "from Bob"
  search opens Bob's copy. Trivial bodies ("ok thanks", empty) can be shared by many unrelated
  copies; that is correct for the analytics, and the filters above keep search exact.
- **Results**: one hit per text (automatic once chunks are shared), labelled with how many
  visible copies and datasets hold it.

### 6.5 `dataset_ids` on the row vs. a join

The filter goes on the `chunk` / `image` / `face` row itself: every visited candidate is checked,
so an on-row array test is cheap where a join or `EXISTS` costs an index probe per candidate.

### 6.6 Why not partition by dataset

A shared row can't live in two partitions, so partitioning by dataset conflicts with storing
content once. Per-dataset partial indexes give the same pruning (and, measured above, the recall
fix) without moving rows. If `chunk` ever needs partitioning for size, partition by hash of
`text_id`. `dataset-partitioning.md` stays valid for per-dataset tables (`file`).

---

## 6b. Read models: Elasticsearch and Neo4j

Postgres stays the source of truth and runs every pipeline step (`docs/datastores.md`), so §2–§4
(what is keyed on what, what gets `dataset_ids`) don't depend on the backend. What changes is each
read model's documents and filters. Both are rebuilt from Postgres, so the switch is a drop and
re-sync, not a migration.

### Elasticsearch

| Index | Today | Proposed |
|---|---|---|
| chunks | `_id` = old chunk id; `dataset_id`, `sha256`, `duplicate_file_ids` | `_id` = new chunk id (`text_id`-based); `text_id`, `dataset_ids` (keyword); `duplicate_file_ids` dropped |
| images | nested `files.dataset_id` (a nested query inside every kNN filter) | flat `dataset_ids` keyword from `image.dataset_ids` |
| faces | `dataset_ids` computed by joining `file` at sync time | read `face.dataset_ids` |
| mentions, texts | `dataset_id`, `file_id` | `dataset_ids`, `text_id` |
| entities, relationships, events | `dataset_ids` | unchanged |

- **No per-dataset indexes.** Elasticsearch applies a kNN filter during the graph walk and switches
  to exact search when the filter matches few documents. Measured 2026-12-16 on a throwaway index
  with the same shape as the Postgres problem (150k Enron + 10k rag chunks, rag = 6%, `bbq_hnsw`,
  window 1000, rescore 3x, since deleted):

  | Scope | Median | Recall median (worst) |
  |---|---|---|
  | rag (6%) | 111 ms | 1.00 (**0.98**) |
  | enron (94%) | 596 ms | 1.00 (0.96) |

  So the partial-index maintenance command (§6.2) is Postgres-only: it skips datasets when
  `chunk_retrieval` / `image` are on Elasticsearch.
- **No row-level security there.** Every read already adds a `terms` filter from the request's scope;
  it now targets `dataset_ids`. Restricted-evidence counts (§5) are a Postgres method, because they
  must look past the scope.
- **Sync.** A `dataset_ids` change bumps `date_updated` (`cipher_touch`), so the read model re-indexes
  the whole document, vector included. The rule from §4 applies here too: write the list at
  creation, and batch changes.

### Neo4j

Neo4j holds only the traversal graph: `(:Entity {id, display_name, dataset_id, ...})` nodes and
typed edges with `dataset_id` (`neo4j/sync.py`). Mentions, attributes and details stay in Postgres.

- **Existing gap.** `Neo4jGraphRepository._stored_edges` returns edges with **no dataset filter**.
  Postgres row-level security hides the entity details loaded afterwards, but the edges and the ids
  they point to can still come back to a viewer who can't see them.
- **Change.** Sync `dataset_ids` onto nodes and edges (lists of strings). Traversal adds
  `AND any(d IN r.dataset_ids WHERE d IN $scope)` (and the same on the far node) when the request is
  scoped (`current_scope()`). Re-sync from scratch (`cipher sync-graph`, full).
- Nothing else changes: entities spanning datasets is already what `dataset_ids` expresses.

---

## 7. Expected effect (estimates from §1, not measured after the change)

| | now | after |
|---|---|---|
| `chunk` rows / GPU embedding time | 1.21M | ~0.66M (−45%) |
| `chunk` table | 40 GB | ~22 GB |
| `extracted_text` rows | 502k | 264k |
| NER / selectors / signatures / language work | per file | per text (−47%) |
| `mention` rows | 17.1M | well under 11.2M (per text per dataset, not measured) |
| A new dataset that overlaps an old one | full re-run | copies only: one lookup per file, then extend `dataset_ids` |
| Semantic search in a mid-size dataset | worst-case recall 0.06 (rag, measured) | partial index: worst 0.96 (measured on the copy) |

---

## 8. Order of work

Each step leaves the system working. Collapsing existing rows is SQL, because identical text gives
identical outputs; no model needs to re-run on the dev DB.

1. ~~Probe~~ done 2026-12-16 (§6); decisions in §9.
2. **Text identity.** Migration: `file.text_id`, `file.metadata` (per-copy metadata),
   `extracted_text.dataset_ids`. Backfill `text_id = sha256(content)`, collapse to one text row
   per id (keep a corrected or mention-corrected row when there is one), and repoint
   `mention_relationship`'s and the API's `extracted_text` references. Extraction then upserts
   text by id.
3. **Analytics keyed on content.** Enrichment rows and queues use `text_id` / `sha256`; steps skip
   keys that already have output. Split NER masking, signature owner and LLM events (§3).
4. **Shared chunks.** `chunk_id_for(text_id, chunk_index, start_offset)` drops `dataset_id`.
   Migration: `chunk.text_id` and `dataset_ids`; drop `file_id` and `duplicate_file_ids`
   (12 files use it); delete duplicates; rekey `mention.chunk_id` with a computed old→new map;
   re-key the Elasticsearch `_id`s. Rebuild HNSW (watch `/dev/shm`, see postgres-shm notes).
5. **Shared mentions.** `mention.text_id` replaces `file_id` as the anchor; `mention.dataset_ids`
   replaces `dataset_id` (RLS `dataset_ids && cipher_scope()`). Collapse copies across all datasets
   (keep reviewed rows and merge correction flags; where copies resolved to different entities,
   list them for review). Decide whether `entity_evidence.file_count` counts texts or copies.
6. **Bytes level.** `dataset_ids` on `image`, `face`, `identity_document`; replace the `EXISTS
   (file)` filters; RLS on the content tables (§5).
7. **Read models** (§6b): Elasticsearch mappings and sync (chunks, images, faces, mentions,
   texts), Neo4j `dataset_ids` plus the traversal scope filter; full re-sync of both.
8. **Per-dataset vector indexes** (§6.2): maintenance command building a partial HNSW index per
   dataset above the exact-path size, and per-dataset `UNION ALL` queries in `chunk_retrieval.py`
   and `image.py`. It fixes today's rag recall, so it can land before the other steps.
9. Docs: `access-control.md`, `search.md`, `pipeline.md`, glossary (**text id**, **copy**), and an
   integration note.

---

## 9. Decisions

Decided 2026-12-16:

1. **Shared corrections: yes.** A correction fixes model output, so it applies to every dataset.
2. **Faces inherit their image's datasets.** Assigning one doesn't change the person's datasets;
   a viewer without access sees a restricted card naming the datasets that grant it (§5).
3. **Chunks shared across datasets** (`dataset_ids`).
4. **Mentions shared**, inheriting their record's datasets (§4).

5. **Resolving adds the mention's datasets to the entity: yes.** Entity summaries (display name,
   aliases) are visible wherever the entity is; evidence is gated (restricted cards).
6. **Resolution scope**: name matches only within the mention's datasets. Exact selectors and shared
   content link across datasets; a person merges the rest, helped by full-name suggestions (§4.1).

Open:

7. **Conflicting resolutions in the dev DB**: when collapsing, copies of one span that resolved to
   different entities in different datasets need a review list (step 5).

---

## 10. Implementation spec (2026-12-16)

The refactor lands at once and is tested with a fresh rebuild of `rag` (Enron is dropped). Migration
`0105_shared_content` changes the schema only; content tables are emptied, not converted.

### 10.1 Tables

| Table | Change |
|---|---|
| `extracted_text` | `id` = **text id** = sha256 of `content` when first stored (never recomputed). Drop `file_id`. Add `dataset_ids text[]` (GIN). Text-derived fields are columns: `language`, `page_count`, `image_pages`, `ocr_pages`, `ocr_model`; `metadata` keeps the rest of what is derived from the text (`quoted_blocks`, `tables`, `document_structure`). |
| `file` | Add `text_id` (FK `extracted_text.id`, `ON DELETE SET NULL`, indexed) and `metadata jsonb` = the copy's own email headers / document properties (`EmailMetadata` / `DocumentMetadata` minus the text fields above). `source_tags` / `message_states` stay. |
| `chunk` | Drop `dataset_id`, `file_id`, `sha256`, `duplicate_file_ids`. Add `text_id` (FK, cascade), `dataset_ids text[]`, `filetype_groups text[]`. `date_content` = earliest copy. Copy fields (union over copies, a pre-filter; the exact one-copy check runs on the page): `sender_addresses`, `recipient_addresses`, `source_tags`, `message_states`, `source_tags_all` / `message_states_all` (on every copy, for excludes), `date_content_min` / `date_content_max`. Id = `sha256(text_id:chunk_index:start_offset)`. A summary chunk is keyed the same way (`chunk_index = -1`). |
| `mention` | Drop `dataset_id`; add `dataset_ids text[]` (GIN). Text spans: `mentioned_type = extracted_text`, `mentioned_id` = text id, `file_id` NULL. Copy-level mentions (email headers, contacts, table rows, identity documents, plates): `file_id` = the copy, `mentioned_id` = the record (a header mention's `mentioned_id` becomes the file id), `dataset_ids` = that file's dataset. |
| `mention_relationship` | `dataset_id` → `dataset_ids` (inherited from its mentions). |
| `image`, `face`, `identity_document` | Add `dataset_ids text[]`. `identity_document` drops `dataset_id`; unique `(sha256, page_number)`. A face copies its image's list. |
| `entity_match`, `entity_relationship_candidate`, `name_group`, `entity_evidence` | Stay per dataset (resolution and counts are per dataset). Rebuilt with `unnest(mention.dataset_ids)`. |

### 10.2 Maintaining `dataset_ids`

- `file` is the source of truth. `cipher_content_datasets(text_ids, sha256s)` (SQL function) recomputes
  `dataset_ids` for those texts, chunks, text mentions, mention relationships, images, faces and identity
  documents from `file`. Steps call it once per batch after writing; ingest calls it for content it
  finds already stored.
- `cipher_dataset_detach` removes the dataset from every content table and deletes rows left with
  no dataset (texts cascade to chunks; images cascade to faces; mentions and identity documents directly).

### 10.3 Access

RLS (`dataset_ids && cipher_scope()`) on `extracted_text`, `chunk`, `mention`, `mention_relationship`,
`image`, `face`, `identity_document`; `file` gets `dataset_id = ANY(cipher_scope())`. Repositories
still write explicit predicates (partial-index pick, BM25 term). Admins and pipelines are
unaffected. Restricted-evidence counts use the owning role and return only counts and dataset ids.

### 10.4 Work

Queues stay per file (status per dataset in the UI). Each step first checks for output under the content
key (text id / sha256) and, when found, marks the file done and extends `dataset_ids`. So a model runs
once per text or bytes.

### 10.5 Reads

Search returns one result per text: the shown copy is the earliest visible file of that text, with
`copyCount` / `datasetCount`. Mention evidence groups by text and lists visible copies. Text pages
(`/files/{id}/text`) resolve the file to its text.
