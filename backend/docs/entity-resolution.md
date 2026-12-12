# Entity resolution

How Cipher decides that a **mention** ("Greg Wexley", `+7 495 123 45 67`, `gwexley@gmail.com`) is a
known **entity**, and that two entities are the same thing. The data model is in
[entities.md](entities.md); words are defined in [glossary.md](glossary.md).

**In one line:** `cipher resolve-entities` groups unresolved names by a folded *name key*, scores each
group against existing entities with one explainable Fellegi–Sunter scorer, then attaches, suggests, or
creates one auto-created entity. An analyst settles the rest on the Entities page (**Verify**, then
**Resolve**).

Design rules that shape everything below:

- **Correctness over recall.** A wrong automatic merge is worse than a missed one. Exactly one rule
  resolves without review; everything else goes to the review queue.
- **CPU only, no model.** Names here are arbitrary people nobody's model has seen, so embeddings add cost
  without adding signal. Transliteration, phonetic keys and culture-aware name parsing do the work.
- **Explainable.** Every decision stores its per-signal reasons (`entity_match.explanation`).
- **Multilingual.** Latin, Cyrillic, Arabic, CJK and mixed scripts; patronymics, double surnames and
  family-name-first are handled, not bolted on.

---

## 1. The run

One call, `cipher resolve-entities` (`resolution.resolution_workflow` →
`resolve_entities.resolve_entities_workflow`). It is a dataset-wide sweep, not a per-file enrichment,
and is incremental unless `--full`.

### Match: one unit per name key

- **Unit = name key.** `normalize_name` folds what never tells two things apart: case, accents, quotes,
  possessives, punctuation, initials, invisible characters, trailing legal forms (`, Inc`, `GmbH`),
  mailbox labels (`(no reply)`), a leading title (`Mr.`) and surname-first order (`Lindqvist, Peter`).
  A unit is every unresolved name mention with that key **plus** every person/organization entity whose
  name or alias has it. Type is not part of the key: `Corvana` the person and `Corvana` the organization
  are one unit, and type becomes a scoring signal.
- **Score the unit, not each spelling,** against entities outside it. The scorer's review band is
  "possibly the same" (`Sam` / `Samuel Whitlock`, `AWS` / `Amazon Web Services`).
- **Short names in context.** A one-word person mention (`Greg`, `Mr. Wexley`) takes the entity of the
  **one** fuller person name in the same file it can stand for. Two candidates decide nothing. This also
  covers greetings (`Hi Greg` in an email whose header names the recipient).
- A unit that is a single auto-created entity with no new mentions is re-scored only when the entity is
  new since the last run.

### Decide: once per unit

| Unit holds | and | then |
|---|---|---|
| auto-created entities of one type | — | fold into the biggest of that type |
| names tagged with a type | an auto-created entity of that type is in the unit | attach the names to it |
| untyped names | the unit has a single type | attach to its keeper (verified first, else most mentions) |
| a verified keeper | the safe rule fires | attach; otherwise suggest |
| entities of different types | — | one merge suggestion per type onto the keeper (Verify tab) |
| no entity, typed and trustworthy (structured, or ≥ `--min-mentions`), not a one-word given name | a **verified** entity clears the safe rule | attach |
| ″ | verified entities in the review band | one Resolve card with suggestions |
| ″ | no verified entity matches | create **one** auto-created entity, even if an auto-created one is close: that pair becomes a merge suggestion under *Match new entities* (Verify tab) |
| no entity, anything else (thin, untyped, or a one-word given name like `Daniel`) | a candidate clears the safe rule | attach |
| ″ | candidates in the review band | one Resolve card with suggestions |
| ″ | nothing matched | left for short names in context, or for later evidence |

**The safe rule** (the only automatic resolution): an exact selector match on a structured header or
contact field (`From: Greg Wexley <gwexley@gmail.com>` where that address already belongs to a person),
types agree, nothing conflicts, and the name really agrees (`require_name_agreement_for_auto`, which
stops a shared family mailbox resolving one relative onto another). An exact *name* match alone is never
automatic: two different people share names.

Rule of thumb: **an auto-created entity is defined by its name; a verified entity by its identity.**

**Order doesn't change the outcome.** Units that can create entities are scored against verified
entities only, so an auto-created entity never blocks another, whether it was made earlier in the run
or in a previous one; close pairs meet in *Match new entities* as merge suggestions. The other units
run after them, against everything that exists. Units go in a fixed order (most mentions, then most
words, then the key) and the keeper ties break by name. Resolving a dataset in one run or in many
passes therefore gives the same entities; only scores that use evolving context (co-mentioned
entities, mention counts) can move a suggestion across a band.

**Who owns an address.** An address belongs to a person when it spells their name or initials
(`gwexley04`, `tfwexley`) or when their name fills most of its header slots. For an address that has
sent mail, only its From names count: the owner chose those. Names other people typed next to it
(`Theodore Wexley` from a building's mailer, `Unit 712 West`) are labels, not ownership. A label one
sender puts on several addresses in the same email (a team list all called `AC Crusaders`, spam that
names every recipient after itself) is ignored. A bare surname (`Wexley`) never claims the address it
spells when a fuller name with that surname is also a candidate (`wexley213` → `Greg Wexley`).

**Same address, same person.** After addresses are linked to the people who write from them, auto-created
people who own the same personal address and whose names agree are merged without review (`Greg Wexley`,
`Greg W` and `Gregory Wexley` on `gwexley04@gmail.com`). Names agree when no part differs and the surnames
match: a nickname, an initial or a middle initial is fine, a different given name never is. On an address
whose owners' given names differ (a family mailbox) nothing with only a surname is merged. Role addresses
(`info@`) don't count, and verified entities are only ever merged into.

**One type per name.** NER tags each mention on its own, so `Yoshua Bengio` can come back as a person in
one email and an organization in another. Resolution decides one type per name from all of the name's
mentions in the dataset, so the order they arrive in doesn't matter. A verified entity's type wins. A
legal form (`Acme, Inc`) means organization, and a known given name next to another word (`Yoshua
Bengio`, `Kevin Oduya`) means person. Otherwise the NER tags decide when one type has at least twice as
many as the other. When the tags split more evenly, nothing is created and the name waits in Resolve.
Each run deletes auto-created entities of the losing type (never verified or analyst-named ones), so
their mentions join the right one. Names made only of function words (`The`, `of the`) are never
resolved.

**One-word person names.** A one-word name the dataset uses as someone's given name more than as a
surname (`Daniel`, when `Daniel Park` or `Daniel Smith` exist) never becomes an entity of its own: it
could be any of them. Short names in context attach it where a full name is in the same file; the rest
wait in the Resolve queue. A one-word surname (`Trump`) or a name no full name uses (`Marcie`, a person
only ever named that way in a PDF) can still become an entity. The rule covers one-word names NER tagged
as an organization too (`Steve`, `Bill`): a given name is far more often a person. Because that depends on which full names
have arrived, each run also deletes auto-created one-word entities whose word has since become a given
name (never verified or analyst-named ones), so their mentions land where a single run would put them.
A name-wide decision (accepting a suggestion for the whole group) is never applied automatically to
later mentions of a word that is the given name of two or more people: one `Daniel → Daniel Park`
must not claim the next `Daniel`, who may be Daniel Smith.

### Display names

`cipher.names.pick_display_name` picks an entity's name from every spelling it is known by, the way an
analyst would, never from which spelling arrived first:

| | People | Organizations |
|---|---|---|
| 1 | Most complete: given name and surname, a full given name over an initial, more name words (`Diane Moyer` over a more common `Diane`) | The full name over its acronym (`Food and Drug Administration` over `FDA`) |
| 2 | — | The everyday name over the legal one (`DoorDash` over `DoorDash, Inc`) |
| 3 | Its own spelling: a structured field such as an email header display name | same |
| 4 | Well-formed: mixed case, every name word capitalized (particles like `van` excepted), accents and original script kept | Mixed case (`Corsair` over `CORSAIR`, unless every sighting is in capitals) |
| 5 | Most mentions, then alphabetical | same |

Titles are dropped from a person's name (`Dr. Diane Moyer` → `Diane Moyer`). The name is picked when an
entity is created, re-picked among spellings on its name key at the end of every run, and re-picked
from both sides on every merge (`fold_entity`). A name an analyst typed (`entity.is_display_name_set`,
set by `PATCH /entities/{id}`) or a verified entity's name is never changed; on a merge the target's
locked name wins, then the source's. Every other spelling stays an alias.

### Derive: once identities are settled

Places (gazetteer, `resolve-locations`), header identifier links (`has_selector`), relationship
suggestions from extractor relations, email-domain employment suggestions, event participant links
(`resolve-event-links`), family suggestions from patronymics (`Ivan Petrovich Sidorov` → parent
`Pyotr Sidorov`; shared patronymic + surname → siblings), then suggestions whose names are now resolved
are closed.

Record attributes: a structured record (identity document, contact card, table row) states attributes
beside a name — date of birth, nationality, sex, place of birth. Once the name resolves, those
attribute mentions take its entity (they stay claims, nothing is copied). An empty
`person.date_of_birth` / `sex` is filled only when every claim on the person agrees; disagreeing claims
fill nothing and stay visible. Then auto-created people with the same full date of birth and agreeing
names merge (birth-date twins, like address twins; every person belonging to the dataset takes part,
including a verified one found in another dataset, which is only merged into; a name agrees with any of
the keeper's names, also with given names left out in order; a sex disagreement keeps them apart), and identity documents are linked to the person their name resolved
to, with their other name forms as aliases and the portrait (`identity_document_links.py`).

### Progress

One `enrichment_run` row (`entity_resolution`) with a bar per step: *Same names*, *Match names*,
*Short names in context*, *Match new entities*, *Places*, *Links and suggestions*. Served at
`GET /enrichments/resolution?datasetId=` and shown on the dataset page.

---

## 2. Review: two questions, two tabs

| Tab | Question | Rows |
|---|---|---|
| **Verify** | *Is this auto-created entity real, or a duplicate?* | Auto-created entities, biggest first, each with its merge suggestions (**merge** / **keep apart**), plus **verify** (`POST /entities/{id}/promote`), edit, mark invalid |
| **Resolve** | *Which entity is this name?* | One card per unit with unresolved names: **accept** / **reject** a suggestion, resolve to another entity, **create new entity**, or **not an entity**. A choice applies to every mention in the group. **Decide per file** lists the files instead (`GET /mentions/unresolved-names/files`), each with the full names already resolved in it offered first, and a choice touches only that file (`fileIds` on `resolve-names` / `dismiss-names`) -- for a name that means different people in different files |

Do Verify first so later resolutions point at checked entities, then run `resolve-entities` again: folded
aliases send old spellings straight to the surviving entity.

Suggestions are `entity_match` rows (no other tables). Confirming one attaches the whole name group and
rejects its siblings; a merge goes through `fold_entity` (repoint every reference, keep the merged name
as an alias, re-key). Each row carries `decision_source` (`analyst` | `sibling_auto` | `reconcile` |
`system_auto`) so analyst labels can be told apart from derived ones.

A chat proposal never changes data: the agent files a pending suggestion (`match_method = assistant`)
or opens the entity page with `?propose=`.

---

## 3. Blocking: which entities could this be?

`PostgresEntityRepository.get_resolution_candidates` is the only place "a possible match" is defined.
It unions, all index-backed, no model:

| Key | Catches |
|---|---|
| exact selector `(dataset, selector_type, normalized_value)` + `has_selector` edges | shared email / phone / passport / handle |
| exact folded name | same spelling |
| transliterated (ICU `Any-Latin`) | `Олена Ковальчук` ↔ `Olena Kovalchuk` |
| phonetic (Double Metaphone / NYSIIS on the transliteration) | `Smith` / `Smyth`, OCR noise |
| sorted tokens | `Wexley Greg` ↔ `Greg Wexley` |
| given + primary surname (culture-aware) | `Владимир Владимирович Путин` ↔ `Vladimir Putin` |
| trigram ≥ 0.3 | partials, middle names, small edits |

Keys live in `entity_name_key (entity_id, key_type, key)`, refreshed on every entity write and rebuilt
by `cipher rekey --name-keys`. A key matching more than `per_key_cap` (200) entities is dropped as
non-discriminative (`li`, `kim`). Candidates are capped at `candidate_limit` (50).

The sweep runs once per **distinct unresolved name**, not per mention, and a prefilter sends names with
no signal at all (no key hit, no co-located selector) straight to provisional or review without a
candidate query.

---

## 4. Scoring: Fellegi–Sunter

Each feature returns a **level** (`exact` / `strong` / `moderate` / `weak` / `none` / `conflict`), each
level carries a weight `log2(m/u)`, and the score is the sum turned into a probability. The weights are
the explanation.

| Feature | Compares |
|---|---|
| `selector_overlap` | selectors in the mention's header field vs the candidate's `has_selector` edges |
| `name_exact`, `name_translit`, `name_phonetic` | folded / transliterated / phonetic keys |
| `name_trigram` | trigram similarity, banded |
| `name_structure` | parsed name parts (`cipher.names.compare_names`; organizations use `compare_org_names`) |
| `address_name` | whether the email address spells the name (`gwexley04@` / Greg Wexley: +; someone else's: soft −) |
| `attribute_agreement` | employer from an extractor `employed_by` / `member_of` edge; DOB, nationality from table rows |
| `co_mention_prior` | resolved names in the same files vs the candidate's graph neighbours |
| `type_agreement` | person vs organization |

A prior per evidence class (`email_header`, `metadata`, `pattern`, `text`, `image`) sets the starting
odds. Name weights are term-frequency adjusted: a match on a rare surname counts for more than one on
"Ali".

**Hard vetoes** (`conflict`, candidate dropped): person vs organization; different DOB; different middle
name, patronymic, Jr/Sr or title; same surname with a different given name. A Jr on one side only caps
the match at moderate. Organization names compare on distinctive words, so `…, Inc` never matches
every other `…, Inc`.

**Name details** (`cipher.names`): culture-aware order (`Surname, Given`, family-first cultures, Russian
document order); run-together initials (`TF Wexley` = `T. F. Wexley`); a nickname table (`Greg` /
`Gregory`, `Sasha` / `Aleksandr`); double-barrelled and maiden surnames; a lone word the dataset uses as
a surname (`Wexley`) compared as one. Rules per culture (East Slavic gendered surnames and patronymics,
Hispanic paternal + maternal surnames, Arabic `bin` / `al-`, CJK family-first, Icelandic `-son` /
`-dóttir`, Germanic particles) are in `libs/cipher-names`. A wrong culture guess weakens a match, never
vetoes it.

### Configuration

`EntityResolutionConfig` (`cipher-schemas` `graph/entity_resolution.py`), set from CLI flags:

| Knob | Default | Meaning |
|---|---|---|
| `auto_threshold` | 0.92 | score at/above which the safe rule may auto-resolve |
| `review_low` | 0.55 | floor for showing a suggestion at all |
| `min_margin` | 0.15 | required lead over the runner-up to auto-resolve |
| `require_name_agreement_for_auto` | on | a selector-backed auto also needs a real name match |
| `create_provisional` | on | create one auto-created entity for unmatched trustworthy units (`--no-create` turns off) |
| `min_mentions` | 2 | trustworthiness floor for creating one |
| `per_key_cap` / `candidate_limit` | 200 / 50 | blocking limits |
| `weights`, `base_prior` | hand-set | Fellegi–Sunter `m`/`u` tables |

`--concurrency` (default 8) scores units in parallel, each on its own session (~6× faster on a large
mailbox). A failed unit is logged and retried on the next run.

---

## 5. Explanations

`entity_match.explanation` stores score, band (`auto` / `review` / `provisional`), the blocking keys that
found the candidate, each feature's level, weight and detail, and the runner-up. It surfaces in:

- Resolve / Verify cards as feature chips (amber, AI/ML colour), with conflicts shown;
- `GET /mentions/{id}/resolution`: candidates and explanations for any mention, including "nothing
  matched", so an analyst can ask why a name didn't resolve;
- the chat agent tool `explain_entity_resolution`.

---

## 6. Limits and not built

- Weights are hand-set. Reviewed `entity_match` rows (feature levels + analyst decision) are the
  training data for calibrating them; the calibration script is not built.
- Resolution is per dataset. A person found separately in two datasets stays two entities until someone
  who can see both merges them ([access-control.md](access-control.md)); cross-dataset suggestions are not
  built.
- No semantic nickname matching beyond the table; name embeddings were removed (migration 0060) and should
  come back only if measured recall on real data needs them.
- `PyICU` is a native dependency; without it transliteration falls back to `unidecode` and recall drops.

## 7. Numbers (`rag`, ~30k files, one mailbox)

| What | Result |
|---|---|
| Full run, `--concurrency 8` | ~150 s (900 s sequential) |
| Name keys | ~7 rows per person/org entity; 1M entities ≈ 8M rows (~500 MB) |
| Name key computation | ~10 µs per entity, pure CPU |
