# Suggesting organization structure

**Partly built** (2026-12-20): signal 1 (name prefix, with shared web domains as support) runs at the
end of `resolve-entities` (`org_structure.py`, method `name_prefix`); see `docs/entities.md`. Signals
2 alone and 4, and the LLM sorting step, are not built. Originally **design only** (2026-12-14). A step that reads a dataset's organizations and suggests which ones are
units of which, so an analyst confirms a hierarchy instead of building it by hand. It never confirms
anything itself: every result is a `sub_org_of` suggestion (or a merge / not-an-organization
suggestion) waiting on review.

Today the hierarchy is built by hand (the edit dialog, "Make sub-organizations of…" on `/organizations`) or
from email signatures, which already suggest a person's unit chain (22 `sub_org_of` suggestions in
the dev database). Both work one organization at a time.

## 1. What Enron looks like

Enron is the test set (rag has almost no hierarchy). Of 88,991 Enron organizations, 1,641 have a
name that starts with "Enron" and isn't Enron itself. The most mentioned show every case the step
must tell apart:

| Name | What it is | Right outcome |
|---|---|---|
| Enron Europe, Enron Canada, Enron Wind, Enron Broadband Services | a unit | `sub_org_of` Enron |
| Enron Europe Global Counterparty | a unit of a unit | `sub_org_of` Enron Europe |
| Enron Net Works / Enron Networks | one unit spelled two ways | merge, then `sub_org_of` Enron |
| Enron Announcements, Enron General Announcements | a mailing list | not an organization |
| `enron,s`, `enron@enron` | an extraction fragment | not an organization |

## 2. Signals

Each signal produces candidate (unit, parent) pairs with a reason; pairs found by two signals rank
first.

1. **The name contains another organization's name.** "Enron Europe" starts with "Enron". The parent
   is the longest existing organization name that is a whole-word prefix, so "Enron Europe Global
   Counterparty" goes under "Enron Europe", not "Enron". What follows the prefix should look like a
   unit: a place (`cipher.places`), a unit word (division, services, group, office, branch, labs) or a
   business line. A parent name that starts many unrelated names ("American", "National") counts
   only when another signal agrees.
2. **Shared email domains.** Organizations linked to `ect.enron.com` and `enron.com` by
   `has_selector` sit under the one with the registrable domain. Two organizations on the same
   registrable domain are a unit or a duplicate, and the name decides which.
3. **Email signatures.** Already built: a signature that lists "Enron Europe" under "Enron" suggests
   the chain.
4. **The same people.** Most people `employed_by` "Enron Wind" also have edges to Enron, and almost
   none to unrelated organizations. This supports a pair; it never creates one alone.

## 3. Sorting each pair

A pair becomes one of:

- **Sub-organization**: a `sub_org_of` suggestion in `entity_relationship_candidate` (no new table), shown in the
  Suggestions panel of the parent's organization page, with the reasons.
- **Same organization**: when the two names fold together (Net Works / Networks) or one is the other
  plus a legal suffix (Inc, Ltd, Corp), it becomes a merge suggestion through name groups, not an edge.
- **Not an organization**: mailing lists, fragments and email addresses become "not an entity"
  suggestions, reviewed like the other ones on Verify.
- **Nothing**: a client, product or brand ("Enron Online" is a trading platform) gets no suggestion.
  Rules settle most pairs; the local LLM can sort what's left from the two names plus a few sentences
  that use the unit's name.

## 4. Where it runs

A pipeline step after `resolve-entities` (it needs settled organizations):
`cipher suggest-org-structure --dataset-name enron`. Re-running it replaces its own open suggestions
and never re-suggests a pair an analyst rejected. It writes nothing an analyst has confirmed.

## 5. Review

- The parent's organization page lists its suggested units with the reasons ("name starts with Enron;
  same domain enron.com"). Accepting one adds the edge, the same as "Make sub-organizations of…".
- Suggestions can be accepted several at a time. Suggestions for 40 Enron units shouldn't take 40
  dialogs.
- Accepting never moves a unit that already has a confirmed parent. That pair is shown as a conflict.

## 6. How to tell it works

Hand-label 200 of the "Enron …" names (unit / same as / not an organization / none) and measure
precision for each outcome. Suggestions are only useful if most are right, so precision comes before
recall. Then check a second dump with less obvious names.

## Open questions

- Should the step also suggest units whose names don't contain the parent's (Portland General Electric
  under Enron)? Only domains and people would support it, and both are weaker.
- Subsidiaries that changed hands: the edge has `date_observed_*`, but nothing sets it yet.
