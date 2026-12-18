# Resolution signal chips: integration notes

**Built** 2026-12-17. How it works: [entity resolution](../entity-resolution.md).

## What it adds
The Verify tab's "May be the same as X" rows show the same signal chips as Resolve and merge
candidates (short label, tooltip with definition + this match's detail + score contribution) instead
of the scorer's raw detail strings. A colour-matched "Signal glossary" popover sits beside "How
resolution works" on the Verify and Resolve tabs. Chip labels are short names ("phonetic
similarity", "email spells name", "name parts"), and the scorer's detail strings are plain language.
The shared-identifier signal says in how many email headers the name sits next to the address and
carries those files (`file_ids`, first 5); its chip opens the first one in a new tab.
Possible alias: a different full name tied to a shared address (2+ headers, at least half of the name's
headers, no shared surname) is a non-vetoing `name_structure` conflict (contribution 0, review band) whose
chip links the emails; one-word aliases no longer cancel a full-name conflict.

## Requires in the target
Entity resolution with `entity_match.explanation.features`, the Verify tab with merge suggestions,
and `FeatureChip` / `RESOLUTION_FEATURE_META` from the Resolve queue.

## Data model
None. Stored explanations keep their old detail text until the next `resolve-entities` run; only
the tooltip shows it.

## Files
- schemas: new `cipher/schemas/graph/resolution_feature.py` (`FeatureLevel`, `ResolutionFeature`
  moved out of `entity_resolution.py`, which re-imports them, to avoid an import cycle with
  `entity.py`). `MergeSuggestion.reasons: list[str]` → `features: list[ResolutionFeature]`.
  `ResolutionFeature.file_ids: list[str] = []` (evidence files).
- datastores: `_merge_suggestions` (postgres `entity.py`, elasticsearch `entity_match.py`) returns
  the top 3 agreeing features as `ResolutionFeature`, not detail strings.
- orchestration: `entity_resolution.py` detail strings for `name_exact`, `name_translit`,
  `name_phonetic`, `address_name` rewritten (`'X' sounds like 'Y'`, not `phonetic key 'TRKSL'`).
- orchestration: `resolve_entities._colocated_selector_values` returns `name -> {selector -> files}`;
  `_resolve_group` / `_mention_scoring_input` take `selector_files`; `MentionScoringInput.selector_files`;
  `score_candidate` fills `file_ids` on `selector_overlap` (`_selector_evidence_files`).
  `_comparable_names` (multi-word names only for a full-name mention) and `_possible_alias`
  (`min_files=2`, `min_share=0.5`) in `entity_resolution.py`; `score_candidate` keeps that conflict
  without the veto and caps the score at `no_name_evidence_cap`.
- cipher-names: `parse.strip_qualifiers` (bracketed notes, trailing ` - qualifier`) applied in
  `parse_name`; `compare_names` retries a conflicting two-word name surname-first (`_surname_first`,
  STRONG, `components["order"] == "swapped"`). Blocking keys from `parse_name` change for such names:
  `cipher rekey --name-keys` refreshes them.
- orchestration `extract_entities._to_mention`: a name span inside a quoted display name before an
  address (`"Wexley, Greg"<g@x.com>`, quoted reply headers) widens to the whole quoted name
  (`_quoted_display_name`); duplicate widened spans collapse to one mention. Needs an entity re-extraction
  of the affected texts to apply.
- cipher-names: `compare_org_names` exact-core explanation reads "same name without legal suffixes…".
- frontend: `features/entities/types.ts` (`MergeSuggestion.features`), `resolution-features.ts`
  (labels/blurbs), `resolution-feature-chip.tsx` (`featureChipClass`), new
  `resolution-signal-glossary.tsx` (`SignalGlossaryList`, `SignalGlossaryButton`),
  `entity-verify-list.tsx` (`MergeSuggestionRow` renders `FeatureChip`), `app/(app)/entities/page.tsx`
  (glossary button), `resolution-guide/page.tsx` (uses `SignalGlossaryList`).

## Order
1. Schemas + datastores + frontend types together (the response field is renamed).
2. Detail-string and label changes, any time.

## Check it works
Entities → Verify: a merge suggestion shows amber chips with tooltips; "Signal glossary" opens the
list with the same colours. After `cipher resolve-entities`, a "shared identifier" chip on Resolve
links to the email header it came from.

## Gotchas
Clients reading `mergeSuggestions[].reasons` break: the field is now `features`.
