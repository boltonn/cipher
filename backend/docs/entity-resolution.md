# Entity resolution

How Cipher decides that a **mention** ("Greg Wexley", `+7 495 123 45 67`, `gwexley@gmail.com`) is a
known **entity**, and that two entities are the same thing. The data model is in
[entities.md](entities.md); words are defined in [glossary.md](glossary.md).

**In one line:** `cipher resolve-entities` groups unresolved names by a folded *name key*, scores each
group against existing entities with one explainable Fellegi–Sunter scorer, then attaches, suggests, or
creates one auto-created entity. An analyst settles the rest on the Entities page (**Verify**, then
**Resolve**).

Design rules that shape everything below:

- **Merge by default what an analyst would accept on sight; undo is one click.** A wrong automatic merge
  is worse than a missed one, so a merge needs a stated rule (below), never a score alone. Each records
  its rule, and **Unmerge name group** on the entity page undoes it for good. Everything else goes to
  the review queue.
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

### What an incremental run rescores

A name's decision depends on its own mentions, the names around it and the entities it could match. Unless
`--full`, a run rescores only the names one of those changed for since the last completed run
(`_names_to_rescore`); the rest keep their decisions and suggestions:

- its mentions were added, removed or re-linked: `name_group.date_mentions_changed` after the last run finished
- a name mention in one of its files changed (its co-mentioned entities)
- an entity it could match changed: `entity.date_updated` after the last run finished, or the entity was created
  or gained / lost mentions (`entity_evidence.date_mentions_changed`) after it *started* -- the last run's own
  new entities, which names scored earlier in that run couldn't see. Those names are found by blocking backwards
  with the forward limits: a shared name key (hot keys skipped), the same name, trigram or substring on
  `name_group.normalized_value` (`ix_name_group_name_trgm`), or an address the entity owns that the name was
  written next to.

The scoring settings are stored with each run (`enrichment_run.params.config`); after a change, or with more than
1,000 changed entities, every name is rescored. The log says `Rescoring N of M names (K unchanged since …)`.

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
  covers greetings (`Hi Greg` in an email whose header names the recipient). A header name that is just its
  own address's local part (`gwexley04 <gwexley04@…>`) takes the entity of whoever owns that address.
  Header-only context is not used otherwise: tested on `rag`, it settled under 2% of one-word names, with
  errors (an author byline) and address-book labels (`friend`, `recipient`) that are not names at all.
- **Ambiguous names** (`ambiguous_names.py`). A one-word person name that two or more verified people could
  be (`Wexley`) is left unresolved and out of the queue, its suggestions kept: an auto-created entity for it
  is taken apart first. Resolution then leaves the name alone; mentions are linked one at a time where their
  text says who (short names in context does the clear ones). Analysts mark or reopen names the same way.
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

**Merge rules** (`cipher.names.merge_rule`; `entity_resolution.merge_rule` adds the veto and the evidence). Two names are one entity without review when:

| Rule | Example |
|---|---|
| `same name`: the same words, only case, punctuation, apostrophes, accents or a credential differ | `Greg T. Wexley` / `Greg T Wexley`, `Zoë` / `Zoe`, `Greg Wexley PhD` / `Greg Wexley` |
| `same name, surname first`: the same words, the order stated by a comma | `Wexley, Greg` / `Greg Wexley` |
| `same name, middle names agree` (person) | `Greg CF Wexley` / `Greg C. Wexley`, `Greg Theodore Wexley` / `Greg T Wexley` |
| `same name, middle name on one side; other evidence agrees` (person) | `Greg T Wexley` / `Greg Wexley` |
| `nickname, same surname; other evidence agrees` (person) | `Wexley, Greg` / `Gregory C. Wexley` |
| `same name, other order; other evidence agrees` (person; one side may add initials) | `Wexley Greg` / `Greg C. Wexley` |
| `given name shortened, same surname; other evidence agrees` (person; cut short with a period) | `Bartholom. Wexley` / `Bartholomew Wexley` |
| `initials agree with the full name; other evidence agrees` (person; given and middle initials) | `G T Wexley CPCU` / `Greg T Wexley` |
| `handle spells the full name; other evidence agrees` (person; given, nickname or initial + surname) | `gregwexley`, `gwexley`, `wexleyg` / `Gregory Wexley` |

"Other evidence" is a strong address, selector, attribute or face match. A trailing copy counter
(`Greg Wexley(2`) is ignored. Never merged by rule: words joined or split differently
(`Depart ment` / `Department`, `Air-ways` / `Airways`), misspellings (`Gregg` / `Greg`), look-alike
letters (a Greek `ο` in a Latin word, styled `𝖰𝗎𝗂𝗅𝗅`), one-word names other than such a handle, a lone
initial for the whole given part (`G. Wexley`), different generational suffixes (`… V`, `Jr`;
credentials such as `CPCU` or `PhD` are not a difference), strings naming several people (`Wexley, Greg; Wexley, Zoe`) or
a file (`Greg Wexley.doc`), and a vetoed pair. No score or margin gate: the rule is the evidence.

*Match names*: a name group whose candidates include exactly one a rule covers attaches to it, unless
that name was unmerged from it before. *Match new entities*: rule links between entities form groups
(`Greg CF Wexley` ~ `Greg C Wexley` ~ `Greg C. Wexley`), so a runner-up that is just another spelling of
the same person holds nothing up. A group folds into its verified entity, else the member with the most
mentions. A group linking two verified entities is left as suggestions, and a person who joined only
through other members joins only if the name agrees with the survivor's. Each merged name gets a
confirmed system resolution to the survivor, recording the rule. The entity page shows the rule beside
the name; **Unmerge name group** rejects that resolution (by you) and sends the name back to Resolve,
so it never returns to that entity. The Resolve stage on the dataset's processing page counts each
rule's merges and unmerges (`GET /enrichments/resolution` → `mergeRules`): a rule people often unmerge
should become a suggestion again.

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
mentions in the dataset, so the order they arrive in doesn't matter. The type of a
verified entity, or one an analyst changed (**Change type**, `entity.is_type_set`), wins. A legal form in
any spelling (`Acme, Inc` -- the name key drops it) means organization, unless NER tagged the name a
person at least 20 times as often (one stray `Greg Wexley Inc` among thousands). A known given
name next to another word (`Yoshua Bengio`, `Kevin Oduya`) means person, provided NER tagged the name a
person at least once (`Rowan University` never is). The dataset's given names are learned only from
names NER mostly tags as people and from verified people -- never from untyped email-header names or
auto-created entities, or a sender called `Best Buy` would teach `best` and make itself a person.
Otherwise the NER tags decide when one type has at least twice as
many as the other. When the tags split more evenly, nothing is created and the name waits in Resolve.
Each run deletes auto-created entities of the losing type (never verified, analyst-named or analyst-typed ones), so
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
| 1 | Most complete: given name and surname, a full given name over an initial, more name words (`Petra Vasko` over a more common `Petra`) | The full name over its acronym (`Food and Drug Administration` over `FDA`) |
| 2 | — | The everyday name over the legal one (`DoorDash` over `DoorDash, Inc`) |
| 3 | Its own spelling: a structured field such as an email header display name | same |
| 4 | Well-formed: mixed case, every name word capitalized (particles like `van` excepted), accents and original script kept | Mixed case (`Corsair` over `CORSAIR`, unless every sighting is in capitals) |
| 5 | Most mentions, then alphabetical | same |

Titles are dropped from a person's name (`Dr. Petra Vasko` → `Petra Vasko`). The name is picked when an
entity is created, re-picked among spellings on its name key at the end of every run, and re-picked
from both sides on every merge (`fold_entity`). A name an analyst typed (`entity.is_display_name_set`,
set by `PATCH /entities/{id}`) or a verified entity's name is never changed; on a merge the target's
locked name wins, then the source's. Every other spelling stays an alias.

### Derive: once identities are settled

Places (gazetteer, `resolve-locations`), national phones folded into the number the dataset states their country for
(`3025550142` into `+13025550142` when that is the only number those digits can be; never a guessed
country), header identifier links (`has_selector`), relationship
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
A model-read birth date that is the same person's checked MRZ date with day and month swapped takes the
MRZ order. Street addresses then become address places (`address_links.py`): each parseable address mention
joins the place for that address, a document's address becomes its holder's `lives_at`, and an address printed
under a person's name is suggested as theirs. A document's `lives_at` is dated by its issue date, a
suggestion by the dates of the texts it is in; an analyst sets when someone lived there on the person page.
These links are evidence (`shared_address`) from the next run (`--full` rescores everyone).

People's phones from mail addressed to them (`phone_links.py`): in an email from a sender who is not a known
person, to an address a person owns, a labelled phone (`Home phone:`, `phone number`, never a fax) written
within 160 characters after that person's name (or a first name that fits) is theirs. Listed by two or more
sender domains it is linked at once; otherwise it is an `addressed_to` suggestion. Each pair is decided once.
Finally every person's phone without a type gets `phone_kind` (home / work / mobile / fax) when two in three
of its labels in the data agree; an analyst can change it on the person page.

### Progress

One `enrichment_run` row (`entity_resolution`) with a bar per step: *Same names*, *Match names*,
*Short names in context*, *Match new entities*, *Places*, *Links and suggestions*. Served at
`GET /enrichments/resolution?datasetId=` and shown on the dataset page.

---

## 2. Review: two questions, two tabs

| Tab | Question | Rows |
|---|---|---|
| **Verify** | *Is this auto-created entity real, or a duplicate?* | Auto-created entities, biggest first, each with its merge suggestions (**merge** / **keep apart**), plus **verify** (`POST /entities/{id}/promote`), edit, mark invalid |
| **Resolve** | *Which entity is this name?* | One card per unit with unresolved names: **accept** / **reject** a suggestion, **link to an existing entity** (the Entities tab search, suggestions listed first), **create new entity**, set it aside as **ambiguous**, or **not an entity**. A choice applies to every mention in the group. **Edit name** fixes a name read too long in every mention at once (`POST /mentions/rename-names`: `Wexley Greg - Hilltop Boys` -> `Wexley Greg`); each mention keeps its own spelling of that part and joins its name group, text mentions become analyst-authored, header mentions keep pairing with their address. **Decide per file** lists the files instead (`GET /mentions/unresolved-names/files`), each with the full names already resolved in it offered first, and a choice touches only that file (`fileIds` on `resolve-names` / `dismiss-names`) -- for a name that means different people in different files |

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
| `shared_address` | `lives_at` addresses of both people (edges and open suggestions): strong when both are edges, moderate when one is a suggestion. Relatives share homes, so names must agree too |
| `face_similarity` | best cosine between the two people's assigned faces (top 20 by quality a side): ≥ 0.61 strong, ≥ 0.45 moderate, never negative. Only when an auto-created person is scored against other entities |
| `type_agreement` | person vs organization |

A prior per evidence class (`email_header`, `metadata`, `pattern`, `text`, `image`) sets the starting
odds. Name weights are term-frequency adjusted: a match on a rare surname counts for more than one on
"Ali".

**Hard vetoes** (`conflict`, candidate dropped): person vs organization; different DOB; different middle
name, patronymic, Jr/Sr or title; same surname with a different given name on every one of the
candidate's names (an alias by middle name, `Theodore Wexley` for Greg Theodore Wexley, doesn't veto
`Greg Wexley`). A given name that starts the other (`Theo` / `Theodore`, `Nich` / `Nicholas`, 3+ letters)
is not a different one: moderate, so reviewed, never merged by rule without the period. A Jr on one side
only caps the match at moderate. Organization names compare on distinctive words, so `…, Inc` never matches
every other `…, Inc`.

A full name is compared against the candidate's multi-word names only; a one-word alias (`Theo`) has no
surname to disagree with and would cancel the conflict. **Possible alias**: a completely different name
(no shared surname) on a shared email address is not vetoed when it sits next to that address in 2+ email
headers and in at least half of the headers it appears in -- a burner account. The `name_structure`
conflict stays on the card (contribution 0), the score is held at the no-name cap, and the chip links the
emails; it is reviewed, never resolved or merged automatically. A one-off pairing (spam addressed to the
wrong name) and a relative on a family mailbox are still vetoed.

**Name details** (`cipher.names`): culture-aware order (`Surname, Given`, family-first cultures, Russian
document order); a two-word name that conflicts is retried surname-first (`Wexley Greg`, as directories
and mailing lists write it) and matches at strong, never exact; a bracketed note (`(Finance)`,
`(customer no. 5550)`) or a trailing ` - team / school` is not part of the name; run-together initials (`TF Wexley` = `T. F. Wexley`); a nickname table (`Greg` /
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

`--concurrency` (default 8) scores units in parallel, each on its own session. Name groups and auto-created
entities go 100 at a time (`_resolve_groups`, `_score_entities`: one query per kind, one commit); a failed chunk
is redone one unit at a time. A failed unit is logged and retried on the next run.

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
- There is no product entity type. A product or campaign a company sends under (`Madden NFL 11` from a game
  publisher's address) scores as a possible alias of the organization and lands in review, because the
  shared-address alias rule (rightly) applies to organizations too.
- `PyICU` is a native dependency; without it transliteration falls back to `unidecode` and recall drops.

## 7. Numbers (`rag`, ~30k files, one mailbox)

| What | Result |
|---|---|
| Full run, `--concurrency 8` (2026-12-17, ~24k name groups, ~24k auto-created entities) | 862 s: names ~290 s, new entities ~550 s |
| Incremental, nothing edited since the last run (34.6k names) | 1,224 names rescored (the last run's own new entities); choosing them 4.3 s |
| Skipped names rescored anyway (1,000 sampled) | same entity, status and score for all 1,000 |
| Name keys | ~7 rows per person/org entity; 1M entities ≈ 8M rows (~500 MB) |
| Name key computation | ~10 µs per entity, pure CPU |
