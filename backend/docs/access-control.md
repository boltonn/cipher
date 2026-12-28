# Access control

Who can see what, how it is enforced, and how to grant it. One rule runs through all of it:

> **You can see a thing if you are a member of at least one dataset it belongs to.**

Admins see everything. There are no per-dataset roles: membership is all-or-nothing. Open
datasets (reference decks) are readable by everyone, but only their members can change them.

---

## 1. Users and membership

| Table / column | Meaning |
|---|---|
| `user.is_admin` | Sees every dataset with no membership rows; creates/deletes datasets and manages users. |
| `user_dataset_access (user_id, dataset_id, date_granted)` | Membership. One row = the user can see and work in that dataset or deck. |
| `dataset.kind` | `files` (ingested data under triage) or `deck` (curated knowledge, no files). |
| `dataset.is_open` | Readable by every signed-in user without membership; writes still need membership. Reference decks only. |
| `dataset.is_discoverable` | Non-members see the dataset listed with a lock (`hasAccess = false`) but can't open it. |
| `user.selected_dataset_ids` | The datasets a user is working in (header picker). Always intersected with access on read. |

Memberships and open datasets are cached per API process for `access_cache_seconds`; a change
made through the API applies immediately, one made from the CLI within that time.

---

## 2. What belongs to datasets, and how it's enforced

### Dataset content: stored once, visible through any dataset holding it

A **file** (a copy) is found in one place and keeps one `dataset_id`. What is derived from its
content is stored once however many copies hold it, and carries `dataset_ids`: every dataset holding
a copy ([proposals/shared-content.md](proposals/shared-content.md)).

| Level | Rows | Datasets |
|---|---|---|
| copy | `file` (path, headers in `file.metadata`, source tags, message states) | `dataset_id` |
| bytes (`sha256`) | `image`, `face`, `identity_document` | `dataset_ids` from the files with those bytes |
| text (`text_id`) | `extracted_text`, `chunk` | `dataset_ids` from the files with `file.text_id` = it |
| evidence | `mention`, `mention_relationship` | a text span: its text's; a copy-level mention (email header, contact, table row): its file's |

`file` is the source of truth: `cipher_content_datasets(text_ids, sha256s)` recomputes the lists
for a batch, and steps write them when they create a row (rewriting a row re-inserts it into every
index). A correction to shared content (OCR text, mention span, identity-document field) applies to
every dataset holding it. Routes still check datasets through `DatasetAccessDep`
(`api/src/cipher/api/deps/access.py`); Elasticsearch and Neo4j apply the same scope themselves
([below](#elasticsearch-and-neo4j-the-same-scope)).

**Evidence you can't see.** A person or entity page counts the evidence about it that sits only in
datasets the reader can't see (mentions, faces, identity documents, events, relationships), and says
where it is: **discoverable** datasets by name, the rest as "N datasets you can't see" ("131 more faces
you don't have access to, in Restricted demo and 1 dataset you can't see"). The entity itself -- its
name, aliases and person details -- is seen by anyone with access to at least one of its datasets; its
dataset chips show a lock for each dataset the reader can't open (by name if discoverable, else
"Restricted dataset"). `cipher_restricted_evidence(entity_id, readable)` is `SECURITY DEFINER`, so it counts past
row-level security but returns only counts and dataset names, never content
(`GET /entities/{id}/restricted-evidence`; empty for admins, who see everything).

**Also found in (discoverable matches).** With **All discoverable datasets** on in a page's dataset picker
(off by default; an info button explains it), the page asks, after its own results load, which
**discoverable** datasets the reader isn't a member of also have a match, and names them. Every check goes
through `match_discoverable()` (`api/deps/access.py`): per discoverable dataset, one after another with no
time limit, it ends the open transaction, scopes row-level security (and so Elasticsearch, which reads the
same scope) to that dataset alone, runs the page's own query with `limit 1`, and keeps only the dataset's
name. Non-discoverable datasets are never checked; admins get nothing (they already see everything).

| Page | Endpoint | Counts as a match | Shown as |
|---|---|---|---|
| Search (keyword or exact match) | `POST /search/text/discoverable` | any keyword hit | "Also found in X…" note; "matches" in the picker |
| Faces (similar to a face or upload) | `POST /faces/search/discoverable` | a face at least as similar as the face-matching threshold (`DEFAULT_FACE_SIMILARITY`) or the reader's higher minimum | one locked tile per dataset |
| Images (similar to an image or upload) | `POST /images/search/discoverable`, `POST /images/search/image/discoverable` | the same or a near-identical photo (`DISCOVERABLE_IMAGE_SIMILARITY` 0.9) | one locked tile per dataset |
| Entities (name search) | `GET /entities/discoverable` | an entity matching the name and filters | "Entities with this name are also in X…" |
| Graph (selected node) | `GET /entities/{id}/restricted-evidence` | the node's relationships held only in datasets you can't open | dashed stand-in pill per dataset beside the node (an overlay, never a graph node) + the inspector note |

Not checked: semantic and hybrid text search and text-to-image search. Nearest-neighbour search always
returns something, and CLIP text-to-image scores don't separate a real query from nonsense (0.265 for
"xyzzy quantum banana" vs 0.283 for "a dog" on the dev data), so there's no honest floor.

**Citations list every copy you can see.** A chat citation or mention evidence on a text span lists
the copies of that text the reader can see (title, dataset, date; at most 20), so one chip stands for
"in 3 files"; a header mention cites its own file. Postgres finds them through `file.text_id` under
row-level security; Elasticsearch mention documents store `dataset_id:file_id` pairs and filter them
by the request's scope on read.

### Serving files and images

Row-level security protects only what is read through the request's scoped Postgres session. Bytes
come from disk, S3 or the blob store by a uri, so every route that serves them checks first, before
any byte is read, keyed on what the URL names:

| URL names | Guard | Routes |
|---|---|---|
| a file id | `get_accessible_file` (`routes/files.py`): 404 when hidden, 403 outside your memberships | `/files/{id}/view`, `/preview`, `/text`, `/table`, `/email`, `/conversation`, `/summary`, `/image`; `/files/{id}/translation*`; `/identity-documents/{id}/image` (after the document's own `dataset_ids` check) |
| content (sha256) | `require_content_access`: a copy of those bytes in one of your datasets | `/images/{id}`, `/images/{id}/view` |
| a face id | `FaceAccessDep`: the face is visible (404 otherwise) and its source image passes `require_content_access` | `/faces/{id}`, `/faces/{id}/view`, `/faces/{id}/thumbnail` |
| a table (sha256) | a file with that hash in your memberships | `/tables/{sha256}` |

Content is shared by sha256, so a check on bytes asks "is this hash in any dataset I can read", and
the uri served is then picked from a copy you can see. A face the reader can't see stops at the guard
(404), so a repository that isn't row-level secured (Elasticsearch, `DATASTORE__FACE`) never gets the id.

**Caching.** Protected responses are `Cache-Control: private` (resized images and face crops
`PRIVATE_IMMUTABLE`, `api/utils.py`; originals and ranges `private, max-age=3600`), never `public`, so
no proxy or CDN can hand them to someone else; `test_content_serving_access.py` fails on a `public`
directive anywhere in the API. An S3 file can be a 307 to a presigned url (`FILE_PRESIGN_SECONDS`,
off by default): that url is a bearer link for its lifetime, sent with `no-store`. Translated
documents are cached on disk (`TRANSLATION_CACHE_URI`) but served only through the file guard.

**Frontend.** Dataset images load in the browser (`<Image unoptimized>`), with the viewer's own
credentials. The Next.js image optimizer fetches server-side without them and caches for everyone,
so `next.config.ts` lets it read only `public/` assets (`localPatterns`, no `remotePatterns`). In
development the `cipher.devUserId` act-as header is sent by axios only; `<img>` loads still run as
Dev Admin, so try image access as another user with `curl -H "X-User-Id: …"`.

### Knowledge: Postgres row-level security

Entities, relationships and events belong to **one or more** datasets or decks:

```text
entity.dataset_ids, entity_relationship.dataset_ids, event.dataset_ids   text[]  (GIN-indexed)
```

There is no single "found-in" dataset: `dataset_ids` alone decides who sees a row, and every row is
in at least one dataset (creating an entity or event without one is refused).

Every API router depends on `get_dataset_access` (`main.py`). For a non-admin it sets the request's
scope, and every Postgres transaction the request opens then runs as the `cipher_member` role
with `cipher.dataset_ids` (readable: memberships plus open datasets) and
`cipher.member_dataset_ids` (writable: memberships) set
(`libs/cipher-datastores/.../postgres/scope.py`). Row-level security policies
(`.../postgres/tables/access.py`) then hide what the user can't see, in every query: lists,
joins, counts, graph traversal, the chat agent's tools. No route can forget, because none does
the check itself.

| Table | Visible when |
|---|---|
| `entity`, `entity_relationship`, `event` | `dataset_ids` overlaps the readable datasets |
| `person`, `organization`, `selector`, `entity_group`, `entity_name_key` | their entity is visible |
| `event_participant`, `event_place` | their event is visible |
| `location` | one of its `dataset_ids` is readable, or its place entity is visible |
| `file` | its `dataset_id` is readable |
| `extracted_text`, `chunk`, `image`, `face`, `identity_document`, `mention`, `mention_relationship` | `dataset_ids` overlaps the readable datasets |
| `entity_match`, `entity_relationship_candidate` | `dataset_id` is readable |
| `name_group`, `entity_evidence`, `dataset_profile`, `table_mapping` | `dataset_id` is readable |
| `contact` | its file is visible |
| `comment` | what it's on (dataset, file, image, entity) is visible |

Every table holding content from the data is in `VISIBILITY` (`tables/access.py`); the few that hold
none are in `NOT_CONTENT` with the reason (e.g. `translation`, a cache keyed by the hash of text the reader
already holds). `tests/test_content_tables_secured.py` fails on a table that is in neither, so a new
table can't ship without deciding.

Writes (insert / update / delete) use the writable datasets, so an open deck is read-only for
non-members. Search keeps its plans under these policies (measured: pg_search top-N and filtered
HNSW, proposals/shared-content.md §6); repositories still write the explicit `dataset_ids`
predicate, which is what picks a per-dataset index.

Admins and pipelines (`cipher ...`) run as the owning role, which row-level security doesn't apply
to. In production, the API's database user must be able to `SET ROLE cipher_member` (the
migration runs `GRANT cipher_member TO CURRENT_USER`; a separate API user needs the same grant).

**Speed.** Postgres checks the policy before any condition whose function isn't marked `LEAKPROOF`, and such a
condition can't use an index: a non-admin opening an email read the whole `file` table. The functions behind
email, name and title lookups are marked (`LEAKPROOF_FUNCTIONS`, `tables/access.py`; checked at every API start,
since a dump doesn't carry the marks). Add one only if neither its result nor its errors can tell a reader
about a hidden row. Casts from text never qualify: `'…'::timestamptz` fails with the value in the message.
Marking needs a Postgres superuser, which RDS doesn't give. So the everyday lookups (an email's copies and
conversation, file names, entity names) don't rely on it: a restricted request runs them through
`cipher_find_files` / `cipher_find_entities` (`LOOKUP_FUNCTIONS`, called by `postgres/lookups.py`). These run as the
tables' owner, so each limits itself to `cipher_scope()` and returns ids only; the query then reads the rows under
the policies. A new lookup by JSON field, `LIKE` or `%` goes there. `cipher_selector_counts`
is there for another reason: the policy on `selector` looks up every selector's entity one at a time. Time every new query as a non-admin on the
largest dataset too, not only as an admin.

An entity outside the viewer's datasets returns **404**, not 403, so its existence isn't
confirmed.

### Elasticsearch and Neo4j: the same scope

Repositories put on Elasticsearch or Neo4j (`DATASTORE__*`) are limited by the same request scope
(`current_scope()`), in one place each, so no method has to remember a filter.

**Elasticsearch.** The API's client is `ScopedElasticsearch` (`elasticsearch/scope.py`), whose
`perform_request` every call goes through. For a restricted request it adds
`terms(<dataset field>: readable)` to the query and to every kNN of a search, count or `msearch`
(`delete_by_query` / `update_by_query`: writable); a `get` / `get_source` / `exists` / `mget` of a document outside
the scope is not found (a by-id `delete` / `update`: outside the writable datasets), as under row-level security.
`VISIBILITY` names each index's dataset field; documents seen through a parent carry the parent's datasets
when projected (a person its entity's, a location its own plus its place entities', a comment what it's on;
relationship and event documents carry `search.dataset_ids`). `NOT_CONTENT` lists the indices with nothing
from the data (datasets, users, search records, tags, face matches), with why. Anything it can't scope
(an unlisted index or endpoint, no index, a `q` query string, suggesters, `global` aggregations,
point-in-time, retrievers) raises `UnscopedRequestError` rather than run. `tests/test_elasticsearch_scope.py`
fails on an index in neither table and checks the filter is sent. Index writes (`bulk`) are the
projection of rows Postgres already let the request write, and the write-through projection itself runs
unrestricted (a document is built from every row behind it), like `cipher sync-search`.

**Neo4j.** Only traversal edges are read from Neo4j (`neo4j/graph.py`); a restricted walk follows an
edge only when the edge and both its ends have a readable dataset. Node names are never returned from
Neo4j: node details come from Postgres, under row-level security.

### How a row gets its datasets

| Event | Datasets added | Where |
|---|---|---|
| a row is created | the datasets the step or analyst gives it (at least one) | the caller |
| a relationship created without datasets (face co-occurrence) | the datasets both ends share | `cipher_seed_dataset_ids` trigger on `entity_relationship` |
| an analyst links two entities | the datasets both ends share (422 if none) | `POST /entities/{id}/relationships` |
| a pipeline step writes an edge that already exists | its dataset joins the edge's | edge upserts (`WITH_EXCLUDED_DATASETS`) |
| a mention held by dataset B is resolved to an entity (pipeline or reviewer) | every dataset in the mention's `dataset_ids` | `cipher_mention_dataset_ids_*` triggers on `mention` |
| a user adds the entity to a dataset or deck | that one; the user must be a member of it | `POST /entities/attach`, `cipher deck attach` |
| two entities are merged | both entities' datasets | `fold_entity` |

The resolver only proposes or picks entities a mention's dataset can already see: ones in that
dataset, or in an open deck (the gazetteer) -- `resolvable_in()`. So a person found separately in
A and B stays two entities until someone who can see both merges them. A merge is the moment
knowledge crosses between datasets.

### Removing

`DELETE /entities/{id}/datasets/{datasetId}` takes a dataset or deck off an entity if you're a
member of it and the entity has no mentions there (409 otherwise: unresolve them first).

Deleting a dataset (`cipher_dataset_detach` trigger) takes it out of every `dataset_ids`. Content
and evidence held only by it are deleted (texts take their chunks, images their faces). Entities,
relationships and events that still belong elsewhere survive in their other datasets; ones left in no
dataset are deleted, verified and analyst-made ones included. A place, selector or group keeps exactly its
entity's datasets (`cipher_detail_dataset_ids`).

Nobody deletes a shared row out from under a dataset they aren't a member of (`postgres/shared_rows.py`).
Deleting an entity, person, relationship, event or place (`DELETE /entities/{id}`, `/persons/{id}`,
`/graph/relationships/{id}`, `/entities/{id}/selectors/{id}`, `/events/{id}`, `/events/mark-invalid`,
`/events/{id}/graph`, `/locations/{id}`) deletes it only when every dataset holding it is one of yours;
otherwise it just leaves your datasets (`delete_or_detach`), and an entity's edges there leave with it
while its mentions found only there are unresolved. An image (content: its datasets are its files') can't
leave a dataset its files are in, so deleting one another dataset also holds is a 403. Corrections of model
output stay shared by design: deleting a mention, a mention relationship or a face, or "not an entity" on a
name group, removes it for every dataset. Admins and pipelines delete outright.

Per-dataset resets (`reset-entities`, `reset-events`, `reset-text`, `extract-signatures --rebuild`,
`read-identity-documents` rebuild) follow the same rule: what only that dataset holds is deleted, shared
knowledge rows just leave it (`delete_or_detach_dataset`), and shared content and its evidence (chunks,
mentions of a text another dataset holds) are kept. `reset-text --all-datasets` clears every chunk, for a
model or chunking change that applies everywhere.

### Reference data

The location gazetteer lives in the open deck **Places gazetteer**. "No datasets" never means
"visible to everyone": an empty `dataset_ids` is admin-only, so a bug can't become a leak.

---

## 3. Decks

A **deck** is a dataset that holds curated knowledge instead of files: a collection of entities
(and their relationships, events, notes) assembled by analysts -- "the Wexley family", "Enron
trading desk", "vendors of interest".

Because a deck **is a dataset**:

- access is the same `user_dataset_access` row and the same scripts;
- adding to a deck is adding its id to `dataset_ids`;
- the header **dataset picker** and every page that honours it (Entities, Persons, Organizations,
  Events, Graph, chat) filter by a deck like any dataset.

**Creating one.** Anyone can create a deck (`New deck` on Datasets, `POST /datasets/decks`, or
**Add to deck → New deck "…"** on an entity); the creator becomes its first member. Adding other
members is an admin action (`cipher access grant`, the `/admin` page).

**The viewer.** A deck opens at `/datasets/{id}`: what it holds by type, and its entities
(searchable, filterable by type, with how many other datasets each is in and a remove action).

**Adding to a deck.** Person, organization and entity pages show an **In** row: the datasets and
decks the entity belongs to (removable when you're a member and it has no mentions there), an
**Add to deck** picker, and "Edits show in all N" when it's in more than one.

**Deck vs group.** A **group** (`entity_type = group`, e.g. a mailing list) is something *found in
the data* and is itself an entity. A **deck** is an analyst's container *for* knowledge and
controls who sees it. A group can be added to a deck like any other entity.

**Open decks.** `is_open = true` (`cipher deck create --open`) makes a deck readable by everyone.
Never set it on a files dataset.

---

## 4. Access scripts

Admin-equivalent, straight to Postgres; output is JSON. Changes reach the API within
`access_cache_seconds`.

```bash
cipher access users                                       # users, admin flag, membership count
cipher access add-user --email a@x.org --name "A B" [--admin]
cipher access grant  --email a@x.org --dataset enron [--dataset rag ...]
cipher access revoke --email a@x.org --dataset enron
cipher access show   --email a@x.org                      # datasets and decks they can see, and why
cipher access members --dataset enron                     # who is a member
cipher access sync   --file memberships.csv [--dry-run]   # email,dataset columns
cipher deck create   --name "Wexley family" [--description ...] [--open]
cipher deck attach   --deck "Wexley family" --entity-id <id> [--entity-id ...]
```

`sync` is the hook for an external entitlement source: export a CSV with `email,dataset` columns
(dataset = a dataset or deck name) and run it. Each listed user's memberships become exactly their
rows; users not in the file are left alone. `--dry-run` prints what would change.

The admin API does the same per user:

```bash
PUT    /admin/users/{id}/datasets/{datasetId}   # add a user to a dataset or deck
DELETE /admin/users/{id}/datasets/{datasetId}   # remove
PUT    /admin/users/{id}/datasets               # replace all memberships
GET    /admin/users/{id}/datasets
```

---

## 5. Decisions

1. **Attaching.** Any member of the target dataset or deck can add an entity they can see.
   Membership is all-or-nothing, with no curator role.
2. **Edits are shared.** Renaming a shared entity changes it in every dataset it is in; the
   entity page says so.
3. **No attribution.** `dataset_ids` is a plain array: it records *which* datasets, not who added
   each one or when. Auditing (who changed what) is the API's request log, which records the user
   on every request (`user_id` in JSON logs, `user=<id>` in text logs).
4. **Chat agent.** A conversation's dataset scope applies to its knowledge reads too
   (`chat.py` restricts the request to it).
5. **Deck export / import is admin only** (JSON of entities, selectors, relationships, events,
   notes) for moving a deck between deployments.
6. **Cross-dataset match proposals.** Resolution may propose that an entity in A is the same as
   one in B, only as a proposal, never automatic. A proposal is shown only to users who can see
   **both** entities (a member of at least one dataset of each); row-level security on
   `entity_match` and `entity` gives exactly that. Accepting it is a merge, so the merged entity
   belongs to both entities' datasets.

---

## 6. Not built yet

- **Cross-dataset match proposals** (decision 6): the resolver doesn't look outside the mention's
  dataset. The Resolve queue only *shows* entities with the same full name (two or more words, no
  initials; exact transliterated or reordered match) that exist only in other datasets you can see,
  as "Same name in other datasets", for a reviewer to link by hand.
- **Deck export / import** (decision 5).
- **Members adding members** to a deck they created: admins only for now.
- **Aliases and notes are stored on the entity row** (`entity.aliases`, `entity.notes`, and
  `person.aliases` / `person.notes` on person pages), so anyone who can see the entity sees all of
  them. They get there by edits (typing them, or a merge keeping the merged entity's names) made
  by someone who could see the evidence, so they follow decision 2 (edits are shared). The
  derived names list ("Names in the evidence") comes from mentions and is filtered per dataset.
  Splitting aliases or notes by dataset would only matter if a merge's names shouldn't travel.
- **A relationship found again in a second dataset** keeps only its first dataset: the pipelines'
  `ON CONFLICT DO NOTHING` inserts don't add the new one.
- **Elasticsearch read model** ([datastores.md](datastores.md)): user-chosen dataset filters on relationship and
  event lists still match the single `dataset_id` (found in); visibility uses `dataset_ids`.
- **Admin listing of entities in no dataset** (visible to admins only, but not gathered anywhere).
