# Merge rules (merge by default): integration notes

**Built** 2026-12-13. How it works: [entity-resolution.md](../entity-resolution.md) ("Merge rules").

## What it adds

`resolve-entities` merges names an analyst would accept on sight without asking (other punctuation,
agreeing middle names, a nickname or handle when an address or selector also agrees), into a verified
entity too, so one person stops showing as several. Every merge records its rule; the entity page
shows it beside the name with **Unmerge name group** (renamed from *Unresolve*), and the Resolve stage
counts each rule's merges and unmerges. Replaces the narrower "sure merge" (auto-created pairs only,
behind the auto score and margin).

## Requires in the target

Entity resolution with name groups, `entity_match` confirmed/rejected rows with `decision_source`
(`system_auto`, `analyst`, `reconcile`) and `explanation.auto_rule`, `fold_entity`,
`POST /entities/{id}/names/unresolve` (`unresolve_name_group` rejects a `system_auto` row), and
`address_twins.same_person`. `cipher-names`: `compare_names` (given / middle / surname components),
`parse_name`, `tokens`, `to_latin`, `fold`.

## Data model

None. Rules ride on `entity_match.explanation.auto_rule` (JSONB).

## Files

- cipher-names: new `merge.py` -- `merge_rule(name, other, *, is_person, evidence)` (all name logic:
  copy marker, several-people / file names, look-alike scripts, word comparison, handles, shortened and
  initial given names, generational suffixes) plus `same_person` (moved from
  `orchestration/address_twins.py`), `handle_spells`, `mixes_scripts`, `strip_copy_marker`; tests
  `tests/test_merge.py`.
- pipelines: `orchestration/entity_resolution.py` -- `merge_rule(name, other, *, entity_type, sc)` replaces
  `sure_merge_rule`: the veto, plus "other evidence" from the scorer's corroborating features, around
  `cipher.names.merge_rule`. `orchestration/resolve_entities.py`
  -- `_score_entity_unit` files every rule-covered candidate as a `_SureMerge` (no top-only, canonical,
  score or margin condition); `_apply_sure_merges` merges by group (union-find, verified survivor, two
  verified = suggestions via new `_suggest_merges`, transitive members must pass `same_person`);
  `_resolve_group` attaches a name group whose candidates include exactly one rule match not in
  `rejected_merge_targets`; new count `names_attached_by_rule`.
- datastores: `postgres/utils.py` `normalize_name` drops a trailing copy counter (`Greg Wexley(2`) via
  `cipher.names.strip_copy_marker`; run `cipher rekey --names` after porting.
- datastores: `repositories/entity_match.py` -- `rejected_merge_targets(provisional_entity_id=None)`
  optional; new `merge_rule_counts(dataset_id)`.
- schemas: `graph/mention.py` `ResolvedName.merge_rule`; `ingestion/enrichment.py` `MergeRuleCount`,
  `SweepRun.merge_rules`.
- API: `routes/entities.py` `GET /entities/{id}/names` fills `mergeRule` (confirmed `system_auto` rows via
  `list_matches`); `routes/enrichments.py` `GET /enrichments/resolution` fills `mergeRules`.
- cipher-names: `parse.py` -- `GENERATIONAL_SUFFIXES` (exported) and `_CREDENTIALS` (CPCU, CFA, CISSP, …)
  form `_SUFFIXES`, so a trailing credential is never read as the surname; `compare.py` uses
  `GENERATIONAL_SUFFIXES`. Changes name keys: run `cipher rekey --name-keys` afterwards.
- analytics: `nerd/model.py` `_merge` trims a trailing list/footnote counter (`Name(2`) off spans
  (`_COUNTER_RE`); test `nerd/tests/test_merge.py`.
- frontend: `features/entities/components/entity-names-panel.tsx` (rule chip, *Unmerge name group* +
  info), `features/entities/types.ts` (`ResolvedName.mergeRule`), `features/datasets/components/
  resolution-stage.tsx` (`MergeRules` table), `features/datasets/types.ts` (`MergeRuleCount`).
- docs: `entity-resolution.md`, `glossary.md` (merge rule, unmerge name group).

## Order

1. `merge_rule` + test (`test_merge_rule`). 2. Resolution changes. 3. Repository + schemas + API.
4. Frontend. 5. NER counter trim; repair existing `Name(2` mentions (trim `surface_text`, `end_offset`,
re-key `normalized_value` with `normalize_name`) with a one-off script. 6. `cipher rekey --name-keys` (parser change). 7. `resolve-entities --full`.

## Check it works

`resolve-entities --full`: `entities_merged` and `names_attached_by_rule` > 0. A verified person's page
lists other spellings with a rule chip; unmerging one sends it to Resolve and the next run doesn't put it
back. `GET /enrichments/resolution?datasetId=` lists `mergeRules` with the unmerge counted.

## Gotchas

- `tokens()` folds look-alike letters (`𝖯𝗋𝗈𝗏𝗂𝖽𝖾`, a Greek `ο`) to plain Latin, so without `_mixes_scripts` a
  spoofed sender merges into the real organization.
- Comparing `"".join(words)` (as the old sure merge did) merges `Depart ment` / `Department`; only
  apostrophes are dropped before comparing.
- The name step must exclude `rejected_merge_targets` for the name key, or an unmerged name group is put
  straight back by the next run.
- `entity_match.status` stores enum names (`CONFIRMED`) but `decision_source` stores values
  (`system_auto`): raw SQL must match both.


## Spellings that came along

An absorbed entity's other spellings are confirmed on the survivor with `explanation.merged_with` = the
absorbed entity's display name (the name the rule matched); `GET /entities/{id}/names` returns it as
`mergedWith` and the names panel shows "came with *name* · *rule*". Merges written before 2026-12-14 have no
`merged_with`.
