# Entities and the knowledge graph

What the entity layer stores, how it connects to files, and how it is built. The catalog of types,
attributes and relationship types is [ontology.md](ontology.md); how names become entities is
[entity-resolution.md](entity-resolution.md); events are §5; words are in [glossary.md](glossary.md).

```
file ──▶ extracted text ──▶ mention ──(resolve)──▶ entity ──relationship──▶ entity
                              │                      │
                              └── chunk_id           ├── person   (faces)
                                                     ├── organization
                                                     ├── location (map point)
                                                     ├── selector
                                                     └── group     (lists, saved sets)
```

---

## 1. The shape: one record per thing

Every entity is a row in **`entity`**: the one id that mentions, relationships, matches, event
participants, comments and tags point at, plus what every type shares: `display_name`, `aliases`,
`tags`, `notes`, `source`, `is_verified`, `is_provisional`, and `dataset_ids` (the datasets it is in, at least
one; who may see it, [access-control.md](access-control.md)). Graph-analytics results live in their own table,
`entity_graph_metric`, so a graph run doesn't mark every entity changed. A column goes on `entity` only when every type can have it and it is
searched across types; everything else is on the type's own table.

**Detail tables** hold one entity's own fields. Every person, organization, selector, group and
vehicle entity has exactly one row, created with it (empty until there is something to put in it):

| Detail table | Fields |
|---|---|
| `person` | `date_of_birth`, `sex`; faces point at it. **Same id** as its entity (`person.id == entity.id`, FK, cascade). |
| `organization` | `country`. Its parent is its one `sub_org_of` edge (cycles rejected), set from the edit dialog or "Make sub-organizations of…" on `/organizations`. |
| `selector` | `selector_type`, `selector_subtype`, `raw_value`, `normalized_value`, `region_hint`, `attributes`. Unique on `(selector_type, normalized_value)`: one selector per identifier, in every dataset its entity is in (`dataset_ids`). |
| `entity_group` | A mailing list, distribution list, shared mailbox, chat group or a set an analyst saved. Unique on `(kind, key)`, shared by every dataset its entity is in (`dataset_ids`). |
| `vehicle` | `make`, `model`, `year`, `color`, `body_type`, `vin`. Its plate is a `license_plate` selector it `has_selector`. |

**Data tables** hold records from the data, most of which never become entities: `location` (a
photo's EXIF point, a geolocated record), `event`, `face`, `image`. An entity points at a row only when
it tells us about other entities (someone's home, a company's office): `entity.location_id`, shared id.
A data row without an entity stays out of the graph.

An entity is **auto-created** (`is_provisional`) when `resolve-entities` made it for a name with no
match. **Verify** (`promote`) or a merge into it clears the flag; analyst-made entities and gazetteer
places never have it.

### Merging

One merge, `fold_entity` (`repositories/_merge.py`), serves analyst merges (Verify, the person merge
dialogs), resolution and rekeying. It moves every row keyed on the source id onto the survivor, keeps
the source's names as aliases, joins notes, keeps `is_verified` if either had it, then runs the type's
own step: a person's faces and face matches move, and `date_of_birth` / `sex` combine. When both sides
hold different values the API answers 409 `mergeConflict` with both values, and the merge dialog asks
which to keep (`choices`); automatic merges keep the survivor's value, since their scoring already
counts a date-of-birth mismatch against the match.

### Selectors are entities

A selector (phone, email, IBAN, domain, …) is its own node, so one phone number seen in three files
and used by two people is **one** node with mentions in all three files and `has_selector` edges to both
people. Communication edges (`emailed`, `called`, `messaged`, `paid`) run **between selectors**: they
exist before anyone is resolved, and a person's communication is the roll-up of their selectors' edges.
The graph view draws that roll-up ("consolidate selectors").

Email headers produce, per participant: a `structured_field` mention of the address (`field_path`
`header.from`, `header.to[1]`, …), a mention of the display name, the `email` selector, and, once the
name resolves, a `has_selector` edge. A role address (`info@`, `noreply@`) is never linked to a person.

---

## 2. Mentions

A **mention** is evidence that an entity has an attribute value (`person.name = "vladimir p"`,
`selector.value = "+15550142"`), anchored at one span. It stays unresolved (`entity_id` null) until
resolution, possibly forever.

| Field | Meaning |
|---|---|
| `entity_type`, `entity_attribute`, `selector_type` | what the extractor says this is |
| `surface_text` / `normalized_value` | the literal span / its canonical form (the resolution key) |
| `mentioned_type` | `extracted_text`, `image` or `structured_field` |
| `start_offset`, `end_offset` | character offsets into `extracted_text.content` (the same contract as chunks) |
| `chunk_id` | the search chunk the span falls in (set at extraction, repaired by `embed-text`) |
| `field_path` | for structured mentions: `header.from`, `contact.name`, `table.<sheet>.<slot>` |
| `provenance` | derived: `text`, `email_header`, `metadata`, `image`, `pattern` |
| `extractor`, `extraction_confidence` | who produced it; `manual` for analyst-drawn spans |

**Not every mention resolves.** Each extractor label maps to a resolution policy
(`ontology.LABEL_TO_MENTION_TARGET`): selectors resolve `by_value` (always); person and organization
names `by_name_match`; addresses and coordinates `by_geocode`; a bare place or facility name is
`manual_only` until the gazetteer or an analyst places it.

**Mention relationships** are relations between two mentions of one text, asserted by an extractor
(GLiNER, an LLM pack, the email-signature reader, a table mapping) or drawn by an analyst, *before*
either end is resolved. They are reviewed (accept / reject / reopen) and become an
`entity_relationship` once both ends resolve.

### Reviewing mentions in the text

On a file's text, analysts draw, relabel (span or type) and delete mentions, and fix relationship
labels. A text an analyst changed is flagged `extracted_text.is_mentions_corrected` with
`mentions_reviewed_by`; its mentions are retraining material, and a relabelled mention becomes
`extractor = manual`. Twin mentions (two extractors labelling the same name) show as one chip.
Re-extraction with `extract-entities --rescan` keeps resolutions.

Faces are not copied into `mention`: the entity profile reads them through the person row (same id).

---

## 3. Relationships

| Table | Holds |
|---|---|
| `entity_relationship` | Confirmed edges: `relationship_type`, `directed`, `weight`, `source` (`manual`, `extraction`, `selector_inference`, `co_mention`, `face_cooccurrence`, `import`), `attributes` (e.g. `role`), `date_observed_start/end`. Unique on `(src, dst, type)`. |
| `entity_relationship_candidate` | Proposed edges awaiting review. Accepting promotes them. |

**Evidence.** `GET /graph/relationships/evidence?srcEntityId=&dstEntityId=&relationshipType=` lists what a
relationship rests on, newest first. It's derived on read from the relationship's type and ends, never
from `source`, so an edge two producers found shows both: mention relationships between the two ends
(*read from text*), emails from one end's address to the other's, a name and identifier in one email
header, contact card or email signature (*listed together*), mapped table rows (`attributes.by_file`),
shared photos, accepted suggestions, and the analyst who added, edited or accepted it
(`reviewed_by` / `date_reviewed`, from the session). On communication edges and a person's
`member_of` a mailing list, each end also stands for the addresses it owns, matching the graph's roll-up.
Shown in the graph's edge inspector and under each row of an entity's Relationships section.

Endpoint rules come from the ontology and are enforced by `ontology.validate_relationship` on every
write. Traversal (`GraphRepository.neighbors` / `traverse` / `top_connections`) is breadth-first,
depth ≤ 3, cycle-safe; `appears_in_photo_with` and `co_mention_of` are skipped unless asked for.
`participant_in` (person → event) is read from `event_participant` at traversal time, never stored,
and only for events an analyst added to the graph (§5); other events have no node and no edge.

---

## 4. Groups and graph analytics

### Groups

A **group** is an entity type: people who belong together without being a formal organization -- a
mailing list, chat group, channel, shared mailbox, team or club -- with or without an address of its own
([ontology.md](ontology.md)).

**Each kind is a Pydantic model** in `schemas/graph/group.py`: `EmailGroupCreate` (an alias, mailing
list, distribution list or shared mailbox), `ChatGroupCreate` (any messaging app; `platform` says which),
`ClubCreate`, `AnalystSetCreate`. Its docstring and field descriptions are the documentation -- `GET /entities/ontology`
serves them as `groupKinds` and the `/docs/ontology` page renders them -- and the model is the check:

- **Creating** (`POST /entities/groups`): the body is a union chosen by `kind` (any casing; no kind =
  `analyst_set`). A kind's required fields fail validation when missing (`address` on an email group,
  `platform` on a chat group). An email group's address is normalized, linked by `has_selector`, and
  becomes its `key` (a chat group's key is its `chatId`); a second group of the same kind with the same
  key is a 409.
  `memberIds` the kind can't take are skipped.
- **Members**: each model's `member_types` says who can join -- people only for a club, people or email
  addresses for an email group, people, phones or handles for a chat group, people or any selector for an
  analyst set. A selector may be `member_of` a group but never an organization
  (`validate_relationship`); `PostgresGroupRepository.check_member` applies the kind's rule when an
  analyst adds or retypes an edge.
- **Roles**: `member_of.attributes.role` into a group is `owner`, `admin` or `member` (`GroupRole`); the
  creator is the owner member. Into an organization `member_of` takes no role. No kind requires an
  owner: the data rarely says who made an alias or list.

| Source | Kind | How |
|---|---|---|
| `List-Id` / `List-Post` / Google Groups headers | `email_group` | `extract-relationships`: one group per normalized `List-Id`, `has_selector` → the list address, `member_of` from posters who resolve to one person. Relayed senders (`"Alex via Tidewater Sports" <mailer@…>`) are credited to the poster's name. |
| `dl-…` / `dl_…` addresses (Exchange naming) | `email_group` | `extract-relationships`, named after the display name senders used; members unknown |
| an analyst | any kind | `POST /entities/groups` with the kind's fields; no extraction step yet for chat groups or clubs |
| an analyst's selection or a community | `analyst_set` | **Save as group** on the graph page (`POST /entities/groups`); steers the next communities run |

A group's traffic stays selector → selector (`emailed` to the list address); the graph roll-up draws it
as the group at read time. One message to a 200-person list is one edge, not 200.

### Graph analytics

`cipher graph-analytics --dataset-name <name>` exports a projection of the graph from Postgres, runs
[`analytics/pygraph`](../analytics/pygraph/README.md) on it in memory (communities, PageRank,
betweenness, coreness, layout, outliers; the projection and metrics are described there), and writes
per-node results to `entity_graph_metric` (one row per entity, dataset and projection), where the graph page, filters
and the agent read them. It reads the whole projection at once, so it is one `enrichment_run` per
dataset on the `cpu` pool, not a per-file queue. Results are model output: shown in the annotation
colour, each number explainable from its features.

**Owner suggestions from shared contacts.** At the end of the run, addresses nobody owns get suggested
owners (`has_selector` candidates, method `shared_contacts`, reviewed on the entity page). The address's
contacts are compared with each person's (rare contacts weigh more); a person whose address ever shared
an email's headers with the candidate is ruled out (one person's two addresses almost never appear on
one email), and so is one whose name the address contradicts. One person must lead the runner-up by
1.5×. On `rag` (one mailbox): precision 100%, recall low (1 of 9 hidden addresses,
`scripts/benchmarks/eval_selector_owners.py`).

**Not built:** suggested groups, a group page with its member table, `emailed` edges from relayed
posters rather than the relay service, list digests.

---

## 5. Events

Dated things people in the data take part in (travel, lodging, reservations, meetings, gatherings,
deliveries), parsed from calendar (`.ics`) files or read from email bodies by an LLM. An event is not an
identity, so it has its own tables; it links to entities (participants) and locations (places) where those
resolve. **It is not in the graph** unless an analyst adds it (below).

**What counts:** something a person in the correspondence takes part in (travels, stays, meets, attends,
receives). Marketing, product announcements, advertised webinars and deadlines are not events.
Extraction favours recall: junk that gets through is cheap to mark invalid in bulk.

### The shape

**`event`** carries what every event has: `event_type` (`travel` | `lodging` | `reservation` |
`meeting` | `gathering` | `delivery` | `other`), `title`, `summary`, `date_start` / `date_end`,
`timezone`, `is_all_day`, `date_precision` (`exact` | `day` | `month` | `year` | `approximate`),
`status` (`confirmed` | `tentative` | `cancelled` | `completed`), `file_id` (the source), extractor,
model, confidence, `is_verified`, tags, notes, `dataset_ids`. Fields only some events have (operator,
confirmation, flight number, nights, party size, amount, carrier, tracking number) live in **`details`**,
a union keyed by `kind` (`TravelDetails`, `LodgingDetails`, `ReservationDetails`, `DeliveryDetails`):
adding a field is an edit to one small model, no migration. `category` (travel / personal / work / admin
/ logistics) is derived from `event_type` (`EVENT_CATEGORY`) and colours the calendar.

The schema is a superset of an iCalendar VEVENT: `UID` (dedup key), `SEQUENCE`, `RRULE` (stored raw, not
expanded), `CATEGORIES`, `CLASS` (→ `sensitivity`), timestamps, `ORGANIZER` / `ATTENDEE` (name,
`mailto:`, `PARTSTAT`, `CUTYPE`) and `GEO` are kept; reminders, free/busy and recurrence instances are not.

| Link table | Points at | Roles | Until resolved |
|---|---|---|---|
| `event_participant` | entity (person / organization / group) | `traveler`, `attendee`, `organizer`, `host`, `guest`; plus `rsvp_status`, `is_resource` (a room is never a person) | `raw_name`, `raw_email` |
| `event_place` | location | `venue`, `origin`, `destination` | `raw_text` |

### Extraction

| Command | Reads | How |
|---|---|---|
| `extract-events` | `.ics` / `text/calendar` files | deterministic parse (`pyparse.parsers.calendar.ics`), one event per VEVENT, `extractor = ics` |
| `extract-events --llm` | email bodies (`--docs`: documents too) | GLiNER gate, then the pyprompt `events` pack, `extractor = llm` (`--llm-only` skips `.ics`) |
| `extract-llm --tasks entities,events` | emails / documents | one LLM call for mentions **and** events (§7) |
| `resolve-event-links` | participants and places | `raw_email` → the selector's owner, then name → existing person / organization / group; place text → an existing location name. Nothing is created. Also runs inside `resolve-entities` |
| `reset-events` | — | drops extraction-built events, keeping manual, verified and added-to-graph ones |

The LLM reads each text **anchored to its authored date** (email `date_sent`, document creation date),
so "next Tuesday" resolves. Events dedupe by `uid`, then `(normalized title, start date)` and
`(type, start date, place)`.

- **The gate.** GLiNER2.5 scores every text first (~18 emails/s on a 3090) for *a person is taking part
  in something* or *a membership*, stored as `tag_scores["event"]`. Files under `--gate-threshold` (0.4)
  are `SKIPPED`, except a 5% sample the LLM still reads to measure what the gate misses; the run ends
  with a gate report (pass rate, events on each side, implied recall). `--no-gate` reads everything. On
  a hand-judged 404-email sample the gate passed ~70% of emails and kept 46 of 48 real events.
- **Labels.** Every file the LLM reads is tagged `event` (found one) or gets `event` as a negative tag
  (found none): training data for a classifier that could replace the zero-shot gate. Marking a file's
  last event invalid moves its tag to the negative side, and re-extraction skips the file.
- **Travel only.** `--travel-only` is for mail full of meetings, where the gate passes most of a corpus
  (73% of a random 602 Enron emails, about 64 hours of LLM time at 1.5 emails/s). GLiNER scores one
  label, *a travel booking, itinerary or arrangements*, stored as `tag_scores["travel"]`, with a 0.5
  default threshold (5.5% of the same Enron sample passed). The LLM runs the `travel_events` pack: trips
  and stays (`travel`, `lodging`) only, no memberships. Files it reads are tagged `travel` positive or
  negative, never `event`: finding no trip says nothing about other events. The travel pass completes the
  files' event extraction, so a later full pass first needs `reset-events`, which also drops the
  travel events it found (the full pass finds trips too).
- **Memberships, same call.** The prompt also lists organizations the recipient belongs to (a welcome,
  renewal, membership card or dues receipt addressed to them; never offers or newsletters).
  `memberships.py` writes them as mentions plus mention relationships: the To-header name `member_of` the
  organization, the organization `located_in` its address. Run `extract-selectors` first so the header
  names exist; inflected languages are matched to the email's own wording (`pyprompt.offsets.find_span`).

### Events in the graph

Extracted events are not graph nodes: on a mailbox most are orders, deliveries and bookings, and drawn
by default they crowd every person's graph (and pulled people who shared a food delivery into
text-search graph expansion). An analyst adds the ones worth following, the way a location becomes a
graph node only when it is an entity:

- **Add to graph** (event panel) → `POST /events/{id}/graph` creates an `event` **entity** with the
  event's id (`entity.event_id`, shared id like `entity.location_id`), `source = manual`, verified, in the
  event's dataset. Adding it again is a no-op. **Remove from graph** → `DELETE /events/{id}/graph`
  deletes the entity and the comments on its page; the event stays.
- Its resolved, non-resource participants join it by **`participant_in`**, read live from
  `event_participant` at traversal time, so later resolution keeps the people current. Events nobody
  added have no node and no edge anywhere: entity pages, `/graph`, the agent's `search_graph`, and
  text-search graph expansion.
- The entity page of an added event (`/entities/{id}`) is its own dossier: participants, the graph
  around it (**Full graph** seeds `/graph` with it, to follow everyone who was there), comments, and
  **Open event** for the event's own panel. On `/graph` events are an ordinary node type under Nodes,
  and `participant_in` an ordinary relationship type.
- The event stays the source of truth: its title is the entity's display name (kept in step on edit);
  dates, details, participants and places are edited on the event. Deleting or marking the event invalid
  deletes its entity (`ON DELETE CASCADE`). `reset-events` keeps added events, as it keeps verified ones.

**API and app.** `/events`: list and filter (dataset, file, type, status, dates, participant, location,
confidence, verified), `GET /events/calendar` (a date window), filter options (`/months`, `/categories`,
`/participants`, `/places`, `/tags`), `GET /events/{id}`, create / update / delete,
`POST /events/mark-invalid` (bulk), participant / place link management, `POST` / `DELETE
/events/{id}/graph` (add to / take out of the graph; `GET /events/{id}` says `isInGraph`). The calendar is in
[viewers.md](viewers.md) §5; person pages list a person's events; the chat agent has `find_events`.

**Not built:** trips (grouping related events), reschedule chains, recurrence expansion, `.ics` export;
a geocoder, so most places from free text stay unresolved.

---

## 6. Faces and persons

| Step | What it does |
|---|---|
| `detect-faces` | InsightFace detection + embedding + `quality_score`, one face set per image content (sha256). |
| `match-faces` | From each person's match anchors, KNN over still-unassigned faces above `--similarity` (default `DEFAULT_FACE_SIMILARITY` 0.61) → **pending** `face_match` rows. Nothing is auto-assigned. Run before clustering. |
| `cluster-faces` | kNN graph over unassigned faces + union-find; each cluster spanning ≥ `--min-images` images becomes an unnamed, unverified person (`source = face_clustering`). Incremental; near an existing clustering person it merges in. |
| `reject-similar-faces` | Faces an analyst marked **not a face** are negative examples; look-alikes ≥ the threshold are auto-rejected (`rejection_method = automatic`). Rejected faces are excluded everywhere and reversible. |
| `link-face-cooccurrence` | Rebuilds `appears_in_photo_with` person ↔ person edges from current faces and matches. Also kept up to date inline whenever a face is assigned, matched, rejected or deleted. Two already-identified people need ≥ `--min-verified-photos` (2) shared photos; a pending match links from the first photo. |

**Match anchors** (`cipher.datastores.face_anchors`, `PostgresFaceRepository.match_anchors`): a person's
representative faces plus, once an analyst has verified faces of them, the average of those faces and up
to five varied ones among them (the most typical first, then each next the least like those picked,
quality ≥ 0.5). A face matches when it is close to any anchor. One reference photo misses other angles,
light and ages: on one person with 147 verified faces, the old single representative found 4% of them,
the average plus five varied faces 99%, with no matches on 252 faces of other people. The anchors move as
faces are verified, so nobody has to re-pick reference photos. Adding a reference face runs the same
search reactively (`potential_matches_for_person`).

**Suggested reference photos** (`GET /persons/{id}/suggested-representatives`): the varied verified faces
not yet reference photos, and `primaryFaceId` when the most typical one sits at least 0.05 closer to the
average than the current primary. The person page shows them after the reference photos, in amber, to
add or set as primary.

**Face status** says who put the face on a person: **Verified** = an analyst assigned it or confirmed a
match (`assignment_method = manual`); **Matched** (amber) = the machine assigned it (clustering, an
identity document) or proposed a person in a pending match; **Unmatched**; **Rejected**. Whether the
person is verified doesn't change it. The name under a face card links to the person (the suggested one
for a pending match).

Faces sort by quality, persons by relevance.

**Merging persons** (`POST /persons/{id}/merge`) and **merging entities** share one repointer
(`repositories/_merge.repoint_entity_references`): faces, matches, event participation, comments,
mentions, relationships and both review queues move to the kept id; self-loops and duplicates are
dropped. `GET /persons/{id}/merge-candidates` ranks persons by face similarity.

---

## 7. Extractors

All extractors emit the shared span contract (`cipher.schemas.graph.spans`: `EntitySpan`,
`RelationSpan`, `SelectorSpan`), so the pipeline can swap them.

| Package | Style | Used by |
|---|---|---|
| `analytics/pyselectors` | deterministic: regex + checksums + cue words, char offsets | `extract-selectors`, table mapping. All selector patterns and validation live here, nowhere else. |
| `analytics/nerd` | fine-tuned token classification (default) | `extract-entities --extractor nerd` |
| `analytics/pygliner` | zero-shot GLiNER2.5: entities **and** relations | `extract-entities --extractor gliner`, the event gate |
| `analytics/pyprompt` | LLM with ontology-locked structured output | `--extractor llm`, `extract-llm`, `extract-events --llm`, `extract-signatures` |

`ontology.NER_LABEL_TO_TYPE`, `NER_LABEL_TO_SELECTOR_TYPE` and `RELATION_LABEL_TO_TYPE` map any
extractor's labels back to the ontology. `extract-entities` skips quoted copies of emails the dataset
already holds, so a thread's names count once.

**LLM passes are slow.** `extract-llm` (entities + events in one call per email) runs
`--concurrency` calls at once, warns past ~8 h projected, refuses more than `--max-files` (15,000)
without `--yes`, and stops if a whole batch fails. Run a `--limit` slice first. With the local LLM on
one GPU, a full mailbox is an overnight job.

### Email signatures (`extract-signatures`)

Reads each email sender's email signature: employer, division or department, title, and work phone /
email / website / address, as reviewable suggestions. Rules decide **which emails are worth asking
about** (cheap, recall-first); the LLM decides **whether there is an email signature and what it says**
(verbatim); plain code **checks everything it returned** before anything is written.

1. **Gate (rules, no model).** Skip bulk mail (`file.source_tags` promotions / updates / social /
   forums; `--include-bulk` reads it). Cut at the first reply/forward marker (`REPLY_MARKERS`), take the
   last 15 non-blank lines, and keep the email only if someone may sign off there (a `FAREWELLS` line,
   the sender's name, or an NER person) **and** there is something to learn (an NER organization, a
   phone, a website, another address). "Thanks,\nGreg" never reaches the model. On `rag` ~5% of emails
   pass.
2. **Read (pyprompt `signature` pack).** The tail plus the sender header. The model answers
   `is_signature` (false for newsletter footers and brand/team sign-offs) and copies out, never
   translates, the person, organizations **broadest first** (company → division → department, each its
   own organization linked `sub_org_of`), role, phones, emails, websites and addresses. Once a sender's
   email signature is known, later emails containing it reuse the answer without a call.
3. **Check.** Every value must appear verbatim; there must be a person and an organization; the signer
   must not contradict the sender (`signer_agreement`: address spelling or header name; across writing
   systems counts as no information); a "person" that *is* the organization, or a bare domain as a
   company name, is dropped.
4. **Write.** Mentions with offsets (they highlight in the email) and mention relations: person
   `employed_by` the deepest unit (`role` attribute), units `sub_org_of` their parent, the organization
   `located_in` the address; phones (and the sending address, once the signer is confirmed) sit by the
   name so resolution adds `has_selector`. A sub-organization matches only within its company.
5. **Review.** After `resolve-entities`: the Entities page **Email signatures** tab (a queue opening a
   per-email workspace), the email viewer's email signature button, and suggestions on the organization
   page ("Names not settled yet" when a name still needs resolving; "Found in signatures" when the
   employer has no entity). `resolve-entities` also proposes **email-domain** employment when most
   email signatures from a domain name one organization (for everyone who sends from or receives mail at
   that domain, with no email signature of their own read), and **sub-organizations by name**: an organization
   whose name starts with another's ("Rowan Athletics" under "Rowan University", through "Rowan"; the
   longest such name wins, a lone generic word like "American" never counts, a shared web domain raises
   the confidence) is suggested `sub_org_of` it (`org_structure.py`, method `name_prefix`). The parent's
   page shows these under **Suggested structure** below the org chart (**Sub-organizations**, with **Accept
   all**), the unit's own page under **Part of**, and the chart draws them dashed until accepted. Before
   suggesting, the step merges names an analyst would merge on sight, recording the rule so **Unmerge
   name group** undoes it: an institution word cut to its initial ("Rowan U" = Rowan University) and a unit
   written with or without its parent's institution word or a possessive ("Rowan University Men's Soccer
   Team" = "Rowans Men's Soccer" = "Rowan Mens Soccer").
6. **Editing the chart.** Drag a unit onto another, then **Move under** or **Merge into** it; or tick
   units (or Ctrl-click) and use **Move under…**, **Merge into…** or **Make top level** in the bar over the
   chart. Only auto-created organizations merge away. Placing a unit by hand answers its pending
   "part of" suggestions: the one it agrees with is confirmed, the rest rejected.
7. **Duplicates.** An auto-created organization that may be an existing one is listed on both pages:
   "This looks like an existing entity" on the new one, **Possible duplicates** on the existing one (an
   auto-created entity: merge in / keep separate; an unresolved name: accept / reject).

**Adding a language:** add its sign-off phrases (lowercase, no punctuation) to `FAREWELLS` and its
quoted-reply openers to `REPLY_MARKERS` in `signature_cues.py`, then run
`libs/cipher-orchestration/tests/test_signature_cues.py`. The model already reads any language; the
lists only decide which emails reach it. **Measuring:** `scripts/make_signature_demo_emails.py` (67
synthetic emails in 8 languages) and `scripts/benchmarks/eval_signatures.py --concurrency 8`, which writes nothing.

---

## 8. API

The entity routes are in `api/src/cipher/api/routes/entities.py` (`/entities`), `mentions.py`,
`mention_relationships.py`, `persons.py` and `faces.py`. Main reads:

| Route | Returns |
|---|---|
| `GET /entities`, `GET /entities/search` | list / filter; fast name + selector lookup |
| `GET /entities/{id}/profile` | the dossier: detail, selectors with sent/received counts, mention counts by provenance, files, related entities, faces |
| `GET /entities/{id}/graph?depth=&types=` | bounded traversal → `{nodes, edges}` |
| `GET /organizations/{id}/structure` | organization chart: parent chain, sub-organizations, locations, people |
| `GET /entities/matches/groups`, `GET /mentions/unresolved-names` | the Resolve queue |
| `GET /mentions/{id}/resolution` | why a mention did or didn't resolve |

Writes are review actions (resolve, merge, promote, mark invalid, assert a relationship), each taking
the reviewer from the session.

## 9. Extending the ontology

In `libs/cipher-schemas/src/cipher/schemas/graph/ontology.py`:

1. Add the enum member (`EntityType`, `SelectorType`, `RelationshipType`).
2. Add its spec (labels, allowed selector types or endpoints, LLM-facing description, example).
3. A new entity type needs a detail table + schema (an Alembic revision). A new relationship or selector
   type needs **no migration**: enums are stored as strings.
4. Add an extractor label and its `NER_LABEL_TO_*` / `RELATION_LABEL_TO_TYPE` entry if a model should
   find it. Selector patterns go in pyselectors.
5. Update [ontology.md](ontology.md). The app's `/docs/ontology` page is served from the registry.

**People in a parent organization's chart.** Accepting an email-signature suggestion records only what the signature
names (`employed_by Rowan University`, role kept). To place the person in a sub-organization, use **Move to…** on the
organization page's People table (role words that match a sub-organization's name are offered first, in amber), tick
several people, or drag a person onto a chart card: `POST /organizations/{id}/people/move` repoints the link within the
same chart and keeps its sources (signature evidence rolls up to parent organizations). With "Include sub-organizations"
on, the People table walks confirmed `sub_org_of` links down from the selected organization. When an analyst settles a
name (accepting a name or merge suggestion, or merging entities), email-signature links waiting on that name become
suggestions straight away, instead of waiting for the next `resolve-entities`.
