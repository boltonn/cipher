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
(`api/src/cipher/api/deps/access.py`), and Elasticsearch repositories apply the same ids as a
required `terms` filter on `dataset_ids`.

**Evidence you can't see.** A person or entity page counts the evidence about it that sits only in
datasets the reader can't see (mentions, faces, identity documents), and names the **discoverable**
datasets that would show it ("You need access to one of: …"); the rest read "a dataset you can't
see". `cipher_restricted_evidence(entity_id, readable)` is `SECURITY DEFINER`, so it counts past
row-level security but returns only counts and dataset names, never content
(`GET /entities/{id}/restricted-evidence`; empty for admins, who see everything).

**Citations list every copy you can see.** A chat citation or mention evidence on a text span lists
the copies of that text the reader can see (title, dataset, date; at most 20), so one chip stands for
"in 3 files"; a header mention cites its own file. Postgres finds them through `file.text_id` under
row-level security; Elasticsearch mention documents store `dataset_id:file_id` pairs and filter them
by the request's scope on read.

### Knowledge: Postgres row-level security

Entities, relationships and events belong to **one or more** datasets or decks:

```text
entity.dataset_ids, entity_relationship.dataset_ids, event.dataset_ids   text[]  (GIN-indexed)
```

`dataset_id` stays as *the dataset it was found in* (null for analyst-made, reference and
face-cluster entities); `dataset_ids` decides who sees it.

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
| `location` | its `dataset_id` is readable, or its place entity is visible |
| `file` | its `dataset_id` is readable |
| `extracted_text`, `chunk`, `image`, `face`, `identity_document`, `mention`, `mention_relationship` | `dataset_ids` overlaps the readable datasets |
| `entity_match`, `entity_relationship_candidate` | `dataset_id` is readable |

Writes (insert / update / delete) use the writable datasets, so an open deck is read-only for
non-members. Search keeps its plans under these policies (measured: pg_search top-N and filtered
HNSW, proposals/shared-content.md §6); repositories still write the explicit `dataset_ids`
predicate, which is what picks a per-dataset index.

Admins and pipelines (`cipher ...`) run as the owning role, which row-level security doesn't apply
to. In production, the API's database user must be able to `SET ROLE cipher_member` (the
migration runs `GRANT cipher_member TO CURRENT_USER`; a separate API user needs the same grant).

An entity outside the viewer's datasets returns **404**, not 403, so its existence isn't
confirmed.

### How a row gets its datasets

| Event | Datasets added | Where |
|---|---|---|
| a row is created | the dataset it was found in | `cipher_seed_dataset_ids` trigger |
| a relationship found in no one dataset (face co-occurrence) | the datasets both ends share | `cipher_seed_relationship_dataset_ids` trigger |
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
and evidence held only by it are deleted (texts take their chunks, images their faces). Rows found
in it that still belong elsewhere survive with their found-in dataset cleared; provisional entities
left in no dataset are deleted. A verified or analyst-made entity left in no dataset is
visible to admins only.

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
- **Elasticsearch read model** ([datastores.md](datastores.md)): entity documents use `dataset_ids`;
  relationship and event documents still use the single `dataset_id`. Postgres-backed reads (the default) are complete.
- **Admin listing of entities in no dataset** (visible to admins only, but not gathered anywhere).
