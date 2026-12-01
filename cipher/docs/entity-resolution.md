# Entity resolution

How Cipher decides that a **mention** ("Nick Bolton", `+7 495 123 45 67`, `nbolton@gmail.com`) is a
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
  mailbox labels (`(no reply)`), a leading title (`Mr.`) and surname-first order (`Strosser, Stephen`).
  A unit is every unresolved name mention with that key **plus** every person/organization entity whose
  name or alias has it. Type is not part of the key: `Adaire` the person and `Adaire` the organization
  are one unit, and type becomes a scoring signal.
- **Score the unit, not each spelling,** against entities outside it. The scorer's review band is
  "possibly the same" (`Matt` / `Matthew Regan`, `AWS` / `Amazon Web Services`).
- **Short names in context.** A one-word person mention (`Nick`, `Mr. Bolton`) takes the entity of the
  **one** fuller person name in the same file it can stand for. Two candidates decide nothing. This also
  covers greetings (`Hi Nick` in an email whose header names the recipient).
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
| no entity | a candidate clears the safe rule | attach |
| no entity | candidates in the review band | one Resolve card with suggestions |
| no entity | nothing matched, typed and trustworthy (structured, or ≥ `--min-mentions`) | create **one** auto-created entity |

**The safe rule** (the only automatic resolution): an exact selector match on a structured header or
contact field (`From: Nick Bolton <nbolton@gmail.com>` where that address already belongs to a person),
types agree, nothing conflicts, and the name really agrees (`require_name_agreement_for_auto`, which
stops a shared family mailbox resolving one relative onto another). An exact *name* match alone is never
automatic: two different people share names.

Rule of thumb: **an auto-created entity is defined by its name; a verified entity by its identity.**

### Derive: once identities are settled

Places (gazetteer, `resolve-locations`), header identifier links (`has_selector`), relationship
suggestions from extractor relations, email-domain employment suggestions, event participant links
(`resolve-event-links`), family suggestions from patronymics (`Ivan Petrovich Sidorov` → parent
`Pyotr Sidorov`; shared patronymic + surname → siblings), then suggestions whose names are now resolved
are closed.

### Progress

One `enrichment_run` row (`entity_resolution`) with a bar per step: *Same names*, *Match names*,
*Short names in context*, *Match new entities*, *Places*, *Links and suggestions*. Served at
`GET /enrichments/resolution?datasetId=` and shown on the dataset page.

---

## 2. Review: two questions, two tabs

| Tab | Question | Rows |
|---|---|---|
| **Verify** | *Is this auto-created entity real, or a duplicate?* | Auto-created entities, biggest first, each with its merge suggestions (**merge** / **keep apart**), plus **verify** (`POST /entities/{id}/promote`), edit, mark invalid |
| **Resolve** | *Which entity is this name?* | One card per unit with unresolved names: **accept** / **reject** a suggestion, resolve to another entity, **create new entity**, or **not an entity**. A choice applies to every mention in the group |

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
| sorted tokens | `Bolton Nick` ↔ `Nick Bolton` |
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
| `address_name` | whether the email address spells the name (`nbolton04@` / Nick Bolton: +; someone else's: soft −) |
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
document order); run-together initials (`EF Bolton` = `E. F. Bolton`); a nickname table (`Matt` /
`Matthew`, `Sasha` / `Aleksandr`); double-barrelled and maiden surnames; a lone word the dataset uses as
a surname (`Bolton`) compared as one. Rules per culture (East Slavic gendered surnames and patronymics,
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
