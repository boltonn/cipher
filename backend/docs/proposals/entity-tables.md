# Entity tables: one record per thing, detail tables for type-specific fields

**Built 2026-12-06** (migrations 0078, 0079); how it works now is in [entities.md](../entities.md) §1.
One change from this design: "auto-created" is its own stored flag, `entity.is_provisional`, not
`not is_verified`, because `is_verified` already means an analyst confirmed the identity and
face-clustered persons are canonical but unverified. Still open: the partial name trigram index (§5)
was left out, since selector pages and the entity browser still search selectors by substring. Cleans up how `entity` relates to the per-type tables
so that every type is created, reviewed, merged and searched the same way, and so a new type
(`vehicle`) is one detail table and a few lines of ontology.

## 1. What the `entity` table is for

Everything here applies to every type; that is why it lives in one table.

1. **One id to point at.** Mentions, relationships, relationship suggestions, resolution reviews,
   name keys, event participants and comments all reference `entity.id`. Without it a relationship
   would store a (type, id) pair the database can't check.
2. **Access.** `dataset_ids` and the row-level security policy, once.
3. **Finding things across types.** Name search, the entity browser, the agent, graph nodes and tag
   filters run before the type is known.
4. **One lifecycle.** Review status, merge and retype (`retype_entity`), which stay cheap because the
   shared fields don't move when the type changes.

**Column rule:** a column goes on `entity` when every type can have it **and** it is searched or
filtered across types. Anything else goes on the type's own table.

## 2. Two kinds of tables

| Kind | Rows are | Examples | Link |
|---|---|---|---|
| **Detail table** | the extra fields of one entity; exactly one row per entity of that type, created with it | person, organization, selector, group, vehicle | keyed by the entity id |
| **Data table** | records from the data; most never become entities | location, event, face, image | an entity *may* point at one row (`entity.location_id`) |

A data table stays out of the graph. A dump of geolocated points from one source stays in `location`
(in the dev DB 154 of 1,240 locations are raw photo points with no entity). A location becomes an
entity only when it tells us about other entities: someone's home, a company's office, a gym. Events
work the same way: their own table, an entity only when an analyst wants one.

## 3. Today vs. proposed

Dev DB, 2026-12-06:

| Type | Entities | Detail rows | Today the row means |
|---|---|---|---|
| selector | 181,560 | 181,560 | always created together (already the proposed rule) |
| organization | 10,098 | 0 | created on first edit |
| person | 17,200 | 44 | "confirmed": `is_provisional` is true while `person_id` is empty |

The person table also copies most of `entity`, which is why there are two merge functions
(`merge_entities` for auto-created entities, `merge_persons` for person records), why `fold_entity`
writes aliases into both tables, and how a person row with no entity can exist (one in the dev DB).

| `person` column | Already on `entity` | Proposed |
|---|---|---|
| `name` | `display_name` | drop from person |
| `aliases`, `notes`, `tags`, `is_verified` | same names | drop from person |
| `source` (manual, face_clustering) | `source` | drop; `EntitySource` gains `face_clustering` |
| `id` (= entity id) | | keep |
| `date_of_birth`, `sex`, dates | | keep |

Person-only facts go on `person`, shaped by how many values they can have:

| Fact | Shape |
|---|---|
| `date_of_death` (+ `is_deceased` for "known dead, date unknown") | column |
| `place_of_birth` | text column as written |
| `nationalities` | `text[]` of ISO 3166 codes (a person can hold several), GIN index |
| employer, home address | edges (`member_of`, `lives_at`), since they point at other entities and change over time |

Nothing moves *onto* `entity`; the person table loses its copies. Faces keep `face.person_id → person.id`.

**Proposed rules**

- Every entity of a detail type has its detail row, created in the same transaction (a mention that
  creates a person entity creates an empty person row; same for an organization).
- Auto-created means `entity.is_verified = false`. `is_provisional` stops looking at `person_id` /
  `location_id`.
- **One merge:** `fold_entity` moves what every type shares, then runs a per-type step. Person: move
  faces and face matches, combine `date_of_birth` / `sex` with the conflict check
  ([knowledge-model.md](knowledge-model.md) §2). `merge_persons` becomes a call to it.
- The persons API and pages stay; they join `person` to `entity` on the shared id and show verified
  people unless asked otherwise.

## 4. Aliases, name keys and selectors

- **Aliases do feed resolution.** `entity_name_key` holds keys derived from `display_name` **and**
  `aliases` (`refresh_entity_name_keys`); resolution queries that table, not the JSONB column, so the
  column itself needs no index.
- **Who has aliases:** person (290 with aliases), organization (728), group (38), places by name
  (Kyiv / Kiev). Selectors have none: a selector's value is its identity. An empty array costs a few
  bytes, so it stays on `entity`.
- **Selectors aren't always exact matches.** `normalize_phone` writes E.164 only when the number states
  its country; otherwise the national digits (`2158952372`), so the same phone can exist as two
  selectors (`+12158952372`). Matching them is a suffix match on the national number; emails differ
  only by case/defanging; plates by look-alike letters (already folded). The index for that belongs on
  the **selector** table (normalized value, plus a reversed or suffix index for phones), not a name
  trigram on `entity`.

## 5. Indexes and scale

- The join on the shared id is a primary-key lookup per row; name search drives from the trigram on
  `entity`, date-of-birth search from `person`. It only gets slow when sorting or paging on one table
  while filtering weakly on the other.
- **The real cost is selectors:** 181k of 200k entities, so every shared index (`ix_entity_name_trgm`,
  tags, verified) is mostly selector rows. Make the name trigram partial
  (`WHERE entity_type <> 'SELECTOR'`) and give selectors their own lookup (§4).
- **Measured person page, 2026-12-06** (heaviest person, 24k mentions): every `/entities/{id}/*` call
  is under 0.35 s. The slow part was faces: each face query de-duplicated the whole `file` table
  (DISTINCT ON sha256, 550k rows) to pick one file per image, so it grew with every file loaded.
  Fixed the same day with per-face LATERAL lookups: `/persons/{id}/representative-faces` 0.75 s →
  0.02 s, `/faces` 0.97 s → 0.04 s. Migration 0077 also fixed the face-match and entity-match
  pending indexes (`'pending'` vs. the stored `'PENDING'`; both matched nothing). Also fixed: the person page pulled each face's
  full source photo (4.6 MB for the hero) and zoomed into it with CSS; it now loads face crops
  (`/faces/{id}/thumbnail`, 11 KB; `?size=640` for the hero, 33 KB) with a **Full photo** link to
  the original, and `/faces/{id}/view?maxSide=1600` gives a resized whole photo. Left: the page's
  requests run in a chain.

## 6. Adding a type: vehicle

- **Ontology:** `EntityType.VEHICLE`; relationships `owns` (person/organization → vehicle),
  `uses` / `drives` (person → vehicle), `has_selector` (vehicle → `license_plate` selector, which
  pyselectors already normalizes), `seen_at` (vehicle → location, with time).
- **`entity`:** display name ("white Toyota Hilux"), aliases ("Bob's truck").
- **`vehicle` detail table:** make, model, year, colour, body type, VIN (indexed).
- **Producers:** plate selectors from text today; an ALPR analytic (from the blackbox video tool)
  would add plate reads from video frames **and images** as selector mentions, with the frame or
  image as evidence.
- **Keeping ALPR false positives down on images.** Plate detection on every image fires on signs,
  posters, screenshots and printed text. Layers, cheapest first:
  1. Gate: a vehicle detector (or a `vehicle` image tag head in setfitcv); images with no vehicle skip ALPR.
  2. The plate box must sit inside a vehicle box, near its lower part.
  3. Plate box size and aspect ratio within what real plates look like at that resolution.
  4. The read must pass `normalize_license_plate` and a per-country plate pattern from pyselectors.
  5. Reader confidence threshold; below it the read is kept as a suggestion (annotation colour), not a selector.
  Measure precision on a labelled sample before running it over a whole dataset.
- Resolution: a vehicle is identified by plate or VIN (selector-style), not by name keys.

## 7. Migration steps

1. Backfill empty `person` rows for person entities and `organization` rows for organization entities.
2. Switch `is_provisional` to `not is_verified` (Python property and the SQL `is_canonical_entity`).
3. Persons API reads name / aliases / tags / notes / verified from `entity`; move the name trigram to
   `entity` (partial, §5); drop the person copies.
4. One merge path: per-type step in `fold_entity`; `merge_persons` calls it; add the conflict check.
5. Selector lookup index (§4); partial name trigram on `entity`.
6. Delete orphan person rows (no entity) after checking them.
7. Then `vehicle`, and events as entities if wanted.

Each step ships an integration note update ([integration/entity-tables.md](../integration/entity-tables.md)).
