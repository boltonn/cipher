# Knowledge model: edge evidence, attribute conflicts, events, vocabularies

**Not built.** These four changes fill gaps found when comparing the entity layer
([entities.md](../entities.md), [ontology.md](../ontology.md)) with standard ontology and
knowledge-graph practice. Every **entity** can already say why it exists, because its mentions are the
evidence. Nothing equivalent yet explains an **edge**, an **attribute value** or an **event**.

| # | Change | Status |
|---|---|---|
| 1 | Every relationship lists its evidence | built |
| 2 | Attribute values come from mentions; conflicts are shown, not dropped | merge-time check built; date reading and the rest open |
| 3 | `event` becomes an entity type | open: own table, in the graph only on request |
| 4 | Controlled vocabularies for `category` and tags | waiting on real data |

---

## 1. Relationship evidence

**Built 2026-12-06**, see [entities.md](../entities.md) §3. Evidence is derived from the type and ends
(not from `source`, which stays one value); `reviewed_by` / `date_reviewed` record the analyst.
Not built: a check for count edges whose evidence is gone.

---

## 2. Attribute values and conflicts

**Today.** The detail columns (`person.date_of_birth`, `person.sex`, `organization.country`,
`location.address`) are typed by hand or set by one producer. Resolution reads
DOB and nationality mentions from structured records (`_record_attributes`). When they disagree,
`_settled` **drops them without a trace**. Nothing on the entity page shows the competing values.
The dev DB has too little to measure yet (74 address mentions on 12 locations).

**Mentions are the claims.** A mention already asserts `entity.<attribute> = value` at a span, so an
attribute's *values* are the distinct `normalized_value`s of its mentions, each with files, extractors
and dates. The detail column holds the **chosen** value.

**The ontology states each attribute's cardinality**, because not every disagreement is a conflict:

| Kind | Examples | Two values mean |
|---|---|---|
| one value | `date_of_birth`, `sex` | a **conflict**: an extraction error, a typo in the source, or two people merged into one entity |
| many values | `nationality`, `alias`, address of an organization | nothing; list them all |
| one value at a time | employer, home address | a history; order the values by evidence date |

`AttributeSpec` in `ontology.py` gets `cardinality` (`one` / `many`) and `is_time_varying`.

**Choosing the value**

1. An analyst's choice wins. It's stored as `entity.attribute_choices` (JSONB:
   `{attribute: {value, chosen_by, date_chosen}}`), a column rather than a new table.
2. Otherwise, if the evidence agrees, its one value is filled in automatically, provisional and shown
   in the annotation colour.
3. Otherwise the value stays empty and the attribute shows as **conflicting** ("2 values").

**Where it shows**

- On the entity page, each attribute shows its value plus "also seen: 1971-03-02 (2 files)". Clicking
  opens that value's mentions, and *Use this value* records the choice.
- An entity-browser filter: has conflicting values.
- Resolution: a one-value conflict that appears **after a merge** is a warning on the Verify row (a
  likely wrong merge), with the files behind each value. Scoring already treats DOB disagreement as
  evidence against a match.
- A merge keeps every mention. Two different analyst choices on a one-value attribute leave it
  conflicting rather than picking one.

**Decided 2026-12-06.** Disagreements are rare because resolution already scores DOB, so build the
smallest part first:

1. **Normalize dates when they are read.** ISO out, and an ambiguous `03/04/1971` resolved from the
   file itself (another date in it with a day above 12 fixes the order) or left unparsed, never guessed.
   Today the vCard parser guesses (`dayfirst=True`).
2. **Merging shows conflicts.** *Built 2026-12-06* (`fold_entity`, 409 `mergeConflict`, the person
   merge dialogs). When an analyst merges two entities whose one-value attributes differ,
   the merge dialog lists both values with their files and asks which to keep (or keep both as
   conflicting). Resolution's automatic merges already treat a DOB disagreement as evidence against.
3. **Evidence that arrives after a merge** is the same case: a later file that disagrees with a merged
   entity's value shows as conflicting on the entity page. *Built 2026-12-12* for persons: the person page's
   "From the data" section lists every value of each attribute with its files, flags a one-value attribute
   with two values (`TypeSpec.one_value_attributes`), and *Use this value* stores a date of birth / sex
   (`GET /entities/{id}/attributes`). No `attribute_choices` column: the person's own field is the choice.

The full design above (cardinality, `attribute_choices`, the browser filter) follows when real data
with DOBs shows how often 3 happens.

---

## 3. Events as an entity type

**Today.** `EntityType` is person, organization, location, selector and group. `event` has its own table,
one row per dedup key from the **first** file that produced it. Later files with the same key are
skipped, so their evidence is lost (the same problem as §1). Participants are `event_participant` rows
(entity id, role, RSVP); `participant_in` is computed when the graph is read. 1,250 events in the dev DB.

**Proposal.** Bridge it the way `person` and `location` are bridged: `entity.event_id == event.id`
(shared id), `EntityType.EVENT`, and `event` stays the detail table.

Gains:

- One id space: comments, tags, access, the graph, agent tools and **merge** work on events the
  same way they do on other entities. The same meeting found in an invite, a reply and a reminder
  becomes one event with three files of evidence.
- Event mentions (title and date spans) become its evidence.
- Event-centric ontologies (CIDOC-CRM, SEM) use the event node to hold facts with more than two
  parties: who, where, when, according to which file. Today those go into edge `attributes` JSON.

Costs and open questions:

- Event matching needs its own blocking (time window + overlapping participants + similar titles), not
  name keys.
- Graph analytics must treat events as a separate kind of node (person–event–person) or leave them out
  of person projections.
- Rule for node vs. edge: an occurrence is an event node when it has more than two participants, its
  own place, time or title, or is referred to by several files (meetings, travel, deliveries). One
  email sent stays a count on an `emailed` edge.

**User position (2026-12-06).** Events stay in their own table and appear in the graph only when an
analyst asks for them; the same holds for organizations. Being an entity type and being drawn in the
graph are separate: organizations are already entities (shared-id bridge) and could be hidden from
the graph by default with no storage change. So the bridge buys merging and evidence; graph display is
a filter.

Order: bridge first (no behaviour change), then keep every file's evidence instead of skipping
duplicates, then event merging.

---

## 4. Vocabularies (categories and tags)

**Waiting on real data.** As of 2026-12-06 the dev DB has no organizations. `location.category` holds
only gazetteer levels (city 826, country 160, admin1 80, region 20, empty 154). The only file/image tag
is `event`. Pin the lists down after the next Enron and `rag` runs: collect the free-text categories the
extractors and analysts produce, count them, then fold them into a list.

**Shape, when it comes:** a small taxonomy in `ontology.py` like the other enums. Each term has
`parent`, `label`, `description` and `aliases` (free-text spellings that map onto it). Storage stays the
term string. A filter on a term includes its descendants (filtering *government* finds *ministry*).

Starting candidates, to be confirmed against data:

- **organization**: company (with division, office, branch, subsidiary as units, which `sub_org_of`
  already models), government (agency, ministry, military, police, court), non-profit, education,
  healthcare, financial, media, religious, political.
- **location**: the gazetteer levels (country, admin1, admin2, city, district), address, facility
  (airport, port, station, hotel, office building, residence, border crossing), natural feature.
- **tags**: stay flat while each tag trains its own classifier head. A hierarchy in the filter UI
  (document → invoice, receipt) can come without changing storage.
