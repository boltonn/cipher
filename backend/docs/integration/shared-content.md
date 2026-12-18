# Shared content: integration notes

**Built** 2026-12-16. Spec: [proposals/shared-content.md](../proposals/shared-content.md) §10. Every
analytic runs once per input (`sha256` for bytes, `text_id` for text) whatever the number of copies or
datasets; outputs carry `dataset_ids`, which row-level security and every dataset filter read.

## Requires in the target
Dataset access with `dataset_ids` + row-level security (`access-control.md`, migration of the
knowledge-access feature), content-keyed `image` / `face` (one row per sha256), pgvector ≥ 0.8 (iterative
scans), the `translation` table.

## Copy (new files)
- `libs/cipher-datastores/migrations/versions/0105_shared_content.py`
- `cipher-datastores`: `postgres/tables/columns.py` (`dataset_ids_column`),
  `postgres/repositories/correspondence.py` (sender/recipient/date conditions on one copy),
  `postgres/vector_indexes.py` (exact / per-dataset partial / shared HNSW pick, `sync_vector_indexes`)
- `cipher-orchestration`: `content_keys.py` (`texts_done`, `images_done`)
- frontend: `features/entities/components/restricted-evidence.tsx`, `features/entities/hooks/use-restricted-evidence.ts`

## Changed in existing files
| Area | Change |
|---|---|
| tables | `extracted_text` (id = text id, `dataset_ids`, columns `language`/`page_count`/`image_pages`/`ocr_pages`/`ocr_model`, no `file_id`); `file` (`text_id`, `metadata`); `chunk` (`text_id`, `dataset_ids`, `filetype_groups`, copy fields; no `file_id`/`dataset_id`/`sha256`/`duplicate_file_ids`); `mention` and `mention_relationship` (`dataset_ids`; relationship `text_id`); `image`/`face`/`identity_document` (`dataset_ids`; identity document unique `(sha256, page_number)`) |
| `tables/access.py` | policies for `file` and the content tables; `cipher_content_datasets`, `cipher_dataset_detach`, `cipher_restricted_evidence` |
| `tables/changes.py` | name-group / evidence staleness via `unnest(dataset_ids)`; parent touches on `text_id` |
| schemas | `content/extraction.py` (`text_id_for`, `TEXT_COLUMNS`, `split_metadata`), `content/search.py` (`chunk_id_for(text_id, …)`, `TextChunk.copy_count`/`dataset_count`), `graph/mention*.py`, `identity/identity_document.py`, `ingestion/database_metrics.py` (`TableScope.DATASETS`) |
| repositories | extracted text (one row per text; copies through `file`), chunk retrieval (copy-field pre-filters, one-copy check, vector path), mention / mention relationship / entity / entity match / tag / database metrics, every Elasticsearch read model (`dataset_ids`, copy fields), Neo4j (`dataset_ids` on nodes and edges, scope filter on traversal) |
| pipeline steps | extract-text, ocr, embed-text, detect-language, extract-selectors, extract-entities, extract-signatures, identity documents, contacts, plates: skip content already processed, mark the copy done, extend `dataset_ids`; header mentions per copy |
| API + frontend | search results `copyCount` / `datasetCount`; citations list every visible copy; restricted-evidence notes; "same name in other datasets" on Resolve; dead `/documents` + `/emails` chunk routes removed |

## Migration
`0105_shared_content` empties `extracted_text`, `chunk`, `mention`, `mention_relationship`, `entity_match`,
`entity_relationship_candidate`, `name_group`, `entity_evidence` (schema only, no conversion); keeps files,
entities, images, faces, identity documents (backfilled `dataset_ids`). No downgrade.

`0117_location_dataset_ids` replaces `location.dataset_id` with `dataset_ids` (no downgrade): an observation is in
its file's dataset; a place (address, gazetteer, analyst-made) is in its entity's datasets. `LocationCreate.dataset_ids`
is required (at least one); `LocationPart` children inherit it. `place_entities(..., dataset_ids=)` and the mention
route's new-location detail pass the datasets in.

`0118_shared_selectors_groups` does the same for `selector` and `entity_group` (no downgrade) and makes them shared:
unique on `(selector_type, normalized_value)` and `(kind, key)`. It folds the per-dataset duplicates through
`fold_entity` (verified, then analyst-made, then oldest kept; it stops the API first or deadlocks on its pool), and
replaces 0117's trigger with `cipher_detail_dataset_ids` on `entity`: a place, selector or group mirrors its entity's
`dataset_ids` (unless the entity has none yet), and `cipher_seed_detail_dataset_ids` seeds a new selector or group
from its entity. `get_or_create_selector(dataset_ids=[...])` (required) and `add_entity_datasets` join an existing
selector or group to a dataset; Elasticsearch entity docs drop `selector_dataset_id` (selectors filter on
`search.dataset_ids`). Deleting a dataset removes it from every array and deletes an unverified selector or group, or
a location, left in none. After it: `cipher sync-search --rebuild --index entities --index locations`.

`0119_drop_found_in_dataset` drops `dataset_id` from `entity`, `entity_relationship` and `event` (no downgrade):
it folds the column into `dataset_ids` first, deletes rows left in no dataset, and drops the
`cipher_seed_dataset_ids` triggers on entity and event (the relationship one keeps only the shared-ends rule).
`EntityCreate.dataset_ids` and `EventCreate.dataset_ids` are required (at least one); `EntityRelationshipCreate`
may leave it empty for the shared-ends rule. Edge upserts add their dataset to an existing edge
(`WITH_EXCLUDED_DATASETS`, `tables/entity_relationship.py`); per-dataset resets take the dataset off shared rows and
delete only rows in that dataset alone. A manual edge needs a dataset both ends share (422). Deleting a dataset now
deletes every entity, relationship and event left in no dataset. Frontend: `Entity`, `EntityRelationship` and
`CipherEvent` carry `datasetIds` only; `soleDatasetId()` (`features/search/links.ts`) scopes a search link when a
record is in one dataset. After it: `cipher sync-search --rebuild --index entities --index events --index relationships`
and a Neo4j resync (edges no longer carry `dataset_id`).

## Config
None. The vector search defaults (`EXACT_SCAN_LIMIT` 20,000, `MAX_SCAN_TUPLES` 100,000) are parameter defaults in
`cipher/datastores/vector_search.py`; the `DATASTORE__VECTORS__*` environment settings were removed.

## Order and checks
1. Apply 0105. 2. Delete the per-file `enrichment` rows of the text steps (TEXT_EXTRACTION, OCR,
TEXT_EMBEDDING, LANGUAGE_DETECTION, SELECTOR_EXTRACTION, ENTITY_EXTRACTION, SIGNATURE_EXTRACTION,
RELATIONSHIP_EXTRACTION, CONTACT_EXTRACTION, IDENTITY_DOCUMENT) and re-run those steps, then
`resolve-entities`. 3. `cipher vector-indexes`. 4. Elasticsearch: rebuild every index (`sync-search`);
Neo4j: `sync-graph --rebuild`.

Checks: `count(file.text_id) > count(extracted_text)` when copies share text; no text, chunk or mention
with empty `dataset_ids`; a member of one dataset sees only that dataset's copies and `copyCount`; deleting
a dataset removes rows only it held and strips its id elsewhere; "from Bob to Alice" never returns a text
whose copies are Bob→John and Mary→Alice.

## Citations, restricted evidence, same-name suggestions

**Copy.**
- `cipher-schemas`: `graph/mention.py` (`MAX_COPIES`, `Mention.copy_file_ids` replaces `copy_file_id`),
  `ingestion/file.py` (`FileCopy`), `interaction/chat.py` (`CitationCopy`, `ChatCitation.copies`),
  `graph/entity.py` (`RestrictedEvidence`, `RestrictedEvidenceKind`, `GrantingDataset`),
  `graph/entity_match.py` (`NameElsewhere`, `NameGroupInQueue.elsewhere`).
- `cipher-names`: `normalize.is_full_name` (exported).
- `cipher-datastores`: `get_copy_cards` on the extracted-text repositories (base, Postgres, Elasticsearch);
  `PostgresEntityRepository.restricted_evidence` and `.same_name_elsewhere`; `RESTRICTED_EVIDENCE_FUNCTION`
  in `tables/access.py` (in `access_sql()` and migration 0105).
- API: `GET /entities/{id}/restricted-evidence`; `GET /mentions/unresolved-names` rows gain `elsewhere`;
  agent `tools.py` `_copies` + `citations.py` `copies=` arguments.
- Frontend: `features/chat` (`CitationCopy`, `inCopy`, "+N copies" popover in `cited-answer.tsx`);
  `features/entities/components/restricted-evidence.tsx` + `hooks/use-restricted-evidence.ts`, placed in
  the Sources, Faces (person page and `EntityFaces`), Identity documents, Events (`PersonEventsSection`) and
  Connections (person page, `EntityRelationships`) sections; locked dataset chips in
  `features/datasets/components/entity-datasets.tsx` (`useDataset(id, { quiet: true })`, so a dataset the
  reader can't see doesn't turn the page into a 403); "Same name in other datasets" in
  `name-resolution-queue.tsx`. Migration 0110 re-creates `cipher_restricted_evidence` with the `event` and
  `relationship` kinds.
- Dev only: `localStorage["cipher.devUserId"]` makes `lib/api-client.ts` send `X-User-Id`, to view the app as
  another user.

**Changed in existing files.** The Elasticsearch mention index gains `search.copies` (`dataset_id:file_id`,
not indexed) and now actually writes `search.copy_file_id`; the text index gains `search.text_id`,
`search.date_created`, `search.display_name`, `search.date_content` and carries the promoted text columns
in `metadata` -- rebuild both indexes.

**Checks.** A reader of one dataset sees "+N copies" listing only that dataset's copies; a non-admin on
a person with faces in a discoverable dataset they lack sees the note naming it; an admin sees none; a
full name in dataset A with an entity of the same name only in dataset B lists it in A's Resolve row.
