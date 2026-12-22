# Ontology reference

The catalog of **entity types**, their **attributes**, **selector types** and **relationship types**.
The source of truth is `libs/cipher-schemas/src/cipher/schemas/graph/ontology.py` plus the detail
schemas next to it; the app's `/docs/ontology` page is served from the same registry. Change the
registry and this page together. How the layer works is [entities.md](entities.md).

## 1. Entity types

Every entity is an `entity` row (the shared fields) plus, for most types, one detail row with its own fields ([entities.md](entities.md) §1).

| Type | Detail | Mention attributes | Selectors it may own |
|---|---|---|---|
| `person` | `person` (`date_of_birth`, `sex`; faces point at it) | `name`, `alias`, `date_of_birth`, `nationality` | phone, email, passport, national_id, iban, bank_card, social_handle, crypto_address |
| `organization` | `country` (ISO alpha-2); parent = its one `sub_org_of` edge | `name`, `alias` | phone, email, iban, bank_card, social_handle, ip, domain |
| `product` | — | `name` | — |
| `location` | GeoJSON shape stored as PostGIS geometry -- point, route (LineString) or area (Polygon); optional: a street address has none -- `name`, `category`, `address`, `city`, `admin_area`, `country`, `source` | `name`, `address`, `coordinate` | — |
| `selector` | `selector_type`, `selector_subtype`, `raw_value`, `normalized_value`, `region_hint`, `attributes` | `value` | — |
| `group` | `kind`, `key`, `platform`, `description` | `name` | phone, email, social_handle |
| `vehicle` | `make`, `model`, `year`, `color`, `body_type`, `vin` | `name` | license_plate |
| `event` | the `event` row itself (same id, `entity.event_id`) | — | — |

Shared node fields: `display_name`, `aliases`, `tags`, `notes`, `source` (`extraction` | `manual` |
`import` | `face_clustering`), `is_verified`, `dataset_id` (found in), `dataset_ids` (visible in).

**Events** are entities only when an analyst adds one to the graph (**Add to graph** on the event).
Extraction never creates one: most extracted events (orders, deliveries, bookings) would only crowd the
graph. An added event shares the event's id, keeps its details in the events table, and is joined to
its resolved participants by `participant_in` ([entities.md](entities.md) §5).

**Organizations** are units too: a division, branch, office or subsidiary is its own organization
whose tags say which, with one `sub_org_of` edge pointing one level up (the only record of the hierarchy). The
building it works from is a `location`, not an organization.

```
Dell                            #company
├─ Dell Technical Division      #division    sub_org_of → Dell
│   └─ Dell Technical Austin    #office      sub_org_of → Dell Technical Division
└─ Dell Financial Services LLC  #subsidiary  sub_org_of → Dell
```

**Groups** (`GroupKind`, one Pydantic model each in `schemas/graph/group.py`): `email_group` (an
alias, mailing list, distribution list or shared mailbox), `chat_group` (any messaging app; its
`platform` says which), `club` (any named group of people: a team, club, committee, band or league -- the
name says which; a group labelled in text starts as one), `analyst_set`. Each model
says what the kind needs and who can join (people, and for some kinds email addresses, phones or handles); members carry a role (`owner`,
`admin`, `member`). A group may have addresses or handles of its own, or none. It is found in the data or
saved by an analyst; it is not a
**name group** (resolution) or a **community** (model output).

**Locations** come from `source` = `name_mention` (a place name located by the gazetteer),
`coordinate_mention` (coordinates in text or a table), `exif`, `geocoded`, `device_gps`, `cell_tower`.
A gazetteer place is an entity's detail; only observed points are drawn on the map.

A location's shape is its `geo_json`; `latitude`/`longitude` are derived from it (a point on its
surface). A route or area can have **location parts**: child rows with `parent_id`, ordered by
`sequence` (from 0) because their points often carry no time. A part takes its parent's file,
dataset, source and selector unless it states its own, and is deleted with it.

Most observed locations are not entities. `selector_type` + `selector_value` (normalized like
`selector.normalized_value`) say whose observation a location is -- the phone a cell tower saw,
the device a photo came from. It reaches a person through the graph (person → `has_selector` →
selector entity with the same type and value) when that link exists, with nothing copied:
`GET /entities/{id}/locations` (the person dossier's Locations section) and `GET /locations?entityId=`.

## 2. Selector types

| Type | Normalized form | Subtypes |
|---|---|---|
| `phone` | E.164 when the number states its country, else national digits (never guessed) | |
| `email` | lowercased, trimmed | |
| `ip` | canonical address | |
| `iban` | compact, mod-97 checked | |
| `bank_card` | digits, Luhn checked | |
| `passport` | as written (context-gated) | |
| `national_id` | country-specific | `ru_inn`, `ru_snils`, `cn_ric`, `ir_code_melli`, `us_ssn` |
| `imei` / `imsi` | digits (IMEI Luhn checked) | |
| `mac_address` | colon hex | |
| `social_handle` | `@name` lowercased | `telegram`, `whatsapp`, `signal`, `instagram`, `twitter`, `facebook`, `vk`, `odnoklassniki`, `tiktok`, `douyin`, `weibo`, `wechat`, `qq`, `eitaa`, `rubika`, `soroush`, `bale`, `skype`, `linkedin`, `youtube`, `snapchat`, `discord`, `aim`, `icq`. A bare `@name` takes its platform from the word before it (`Twitter: @name`) |
| `crypto_address` | as-is | `btc_address`, `eth_address`, `xmr_address`, `tron_address` |
| `license_plate` | uppercased, spaces stripped | |
| `domain` | registrable domain (`target.com`); an organization's website, never a name | |

Patterns, checksums and cue words live in `analytics/pyselectors`.

## 3. Relationship types

| Type | Direction (inverse) | Source → destination | Meaning |
|---|---|---|---|
| `has_selector` | directed (`selector_of`) | person, organization, group, vehicle → selector | uses this identifier; a group is reached at it; a vehicle carries this plate. Shared selectors are resolution evidence |
| `member_of` | directed (`has_member`) | person → organization, group; selector → group | belongs to, not necessarily works for: club, association, board, loyalty program, list posting; also a contact card's company with no proof of employment. Into a group: the kind decides who can join, `attributes.role` = owner/admin/member |
| `employed_by` | directed (`employs`) | person → organization | works for (email signature, staff list); `attributes.role` = title |
| `sub_org_of` | directed (`has_sub_org`) | organization → organization | a unit under its parent; at most one per organization |
| `located_in` | directed (`location_of`) | person, organization, location → location | at or within a place |
| `lives_at` | directed (`home_of`) | person → location | a home address: on the person's identity document (edge), or printed under their name in a letter (suggestion, `address_block`) |
| `owns` | directed (`owned_by`) | person, organization → organization, location, vehicle | owns a company, property or vehicle |
| `uses` | directed (`used_by`) | person, organization → vehicle | drives or runs a vehicle it may not own (company car, rental) |
| `emailed` | directed (`emailed_by`) | selector → selector | `weight` = emails; a reply is its own edge back |
| `called` | directed (`called_by`) | selector → selector | `weight` = calls |
| `messaged` | directed (`messaged_by`) | selector → selector | `weight` = messages |
| `paid` | directed (`paid_by`) | selector → selector | `weight` = payments |
| `family_of` | symmetric | person ↔ person | `attributes.role` from the source's side (parent, sibling, spouse) |
| `appears_in_photo_with` | symmetric | person ↔ person | shared photos; not walked by default |
| `co_mention_of` | symmetric | any ↔ any | same piece of text, optionally within a set distance; off by default in traversal (too many edges); no producer yet |
| `participant_in` | directed | person, organization → event | read from `event_participant`, never stored; only to events added to the graph |

**Communication is between selectors**, so it exists before anyone is resolved and never needs
rewriting when a resolution changes; a person's communication is their selectors' edges.

**Not edge types, on purpose:** two things that are the same are *merged*, never linked; a subsidiary
is `sub_org_of` with `category = subsidiary`; an address-book link waits for a source that says whose
address book it is.

Edge fields: `directed`, `weight`, `source`, `attributes` (JSONB), `date_observed_start` /
`date_observed_end`. `ontology.validate_relationship` enforces the endpoints on every write.
`ontology.EDGE_ATTRIBUTES` declares what an edge type may carry in `attributes`, with a label
and its values (none = free text): `has_selector.phone_kind`, `member_of.role` (into a group),
`employed_by.role` (**job title**, free text), `family_of.role`; `participant_in` carries `role` and
`rsvp_status`. The ontology API serves them as `attributes`, and the UI labels values from them.

## 4. Mentions and resolution policy

A mention asserts `entity.<attribute> = normalized_value` at one span ([entities.md](entities.md) §2).
Each extractor label maps to a target and a resolution policy (`ontology.LABEL_TO_MENTION_TARGET`):

| Label | → type.attribute | Resolution |
|---|---|---|
| `person` | person.name | `by_name_match`: attach to an existing entity; one auto-created entity only per trustworthy unit |
| `organization`, `company` | organization.name | `by_name_match` |
| `location`, `facility` | location.name | `manual_only`: waits for the gazetteer or an analyst |
| `address`, `coordinate` | location.address / .coordinate | `by_geocode` |
| `phone number`, `email address`, `ip address`, `passport number`, `national id number`, `imsi`, `bank account number` (→ iban), `payment card number` (→ bank_card), `social media handle`, `cryptocurrency address` | selector.value | `by_value`: normalize, then create-or-attach on the unique value |

**Relation labels** (GLiNER / LLM): has phone or email, member of, employed by, part of organization
(→ `sub_org_of`), located in, family of, owns.

## 5. Extending

See [entities.md](entities.md) §9.

## 6. Why not OWL, RDF or a triple store

The ontology is a code registry over Postgres, not OWL classes in an RDF triple store, on purpose.
Those standards are for exchanging data with other linked-data systems, inferring facts under an
open-world assumption, and querying across organisations with SPARQL. None of that is needed today:

- **Nothing to exchange with.** Data moves between CIPHER deployments as deck JSON. A partner that needs
  RDF, STIX or schema.org would get an **exporter** that maps each type to that vocabulary; storage stays as it is.
- **The hard problems are evidence, resolution, review and access.** Mentions, review flags and
  row-level security are rows and columns here. In RDF, provenance on a statement needs reification or
  RDF-star, and per-dataset access would have to be rebuilt.
- **Writes are validated under a closed world.** `validate_relationship` rejects an edge with the wrong
  endpoints, which is SHACL-style checking, not OWL inference. Under OWL's open-world assumption a
  missing or unexpected fact is *unknown*, not an error.
- **The little inference needed is code:** inverse names, symmetric edges, `sub_org_of` chains and the
  `has_selector` roll-up are a few lines in the repositories.
- **One query engine.** Keyword, vector (pgvector), geographic (PostGIS) and graph filters join in one
  SQL statement. A triple store would split them.
- **The LLM reads the registry directly** (`ontology_summary_for_llm`); it doesn't need OWL.

Revisit if a partner requires RDF interchange (write the exporter first), if many inference rules
are needed (more than a handful of hand-written ones), or if queries must span other organisations' graphs.
