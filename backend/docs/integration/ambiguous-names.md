# Ambiguous names and review defaults: integration notes

**Built** 2026-12-14. How it works: [entity-resolution.md](../entity-resolution.md) ("Ambiguous names").

## What it adds

- **Ambiguous name groups.** A name that could be several entities (`Wexley` shared by two people) is marked
  ambiguous: it stays unresolved and leaves the Resolve queue, and its suggestions are kept so a mention can be
  linked one at a time. **Ambiguous** (with an info icon) on a Resolve card, and on a Verify row, where the
  auto-created entity is taken apart (mentions back to unresolved, its merge suggestions moved onto its name).
  The Ambiguous filter in Resolve lists them, with **Reopen**.
- **Automatic.** `resolve-entities` takes apart auto-created one-word people with merge suggestions to two or
  more verified people the word fits (`short_name_refers_to`), marks unresolved one-word names suggested for two
  or more verified people, and skips ambiguous names when resolving. An analyst's decision either way is kept.
- **Review lists open on the most-mentioned.** A "Min. mentions" number (type it, − / +, or Up / Down; 1 shows all) starts at 10 on Verify and 3 on Resolve
  (hidden while searching, focused on one entity, or listing Ambiguous). Verify's intro says auto-created entities
  already work in search, the graph and chat.

- **Filter row under the search bar** (shared `components/filter-group.tsx`, also used by Search): Resolve has
  Show (to resolve / ambiguous), Suggestion, "Mentions at least"; Verify has Type (entity-type icons) and
  "Mentions at least". Both have an **Include promotional mail** switch, off by default: names seen only in mail
  the client filed under promotions / updates / social / forums are left out until it is switched on.

- **Sort and tab counts.** Both lists have a Sort dropdown of plain measures: Most files (default; then most mentions), Most mentions, Name; Verify also Newest (`EntitySortField.FILE_COUNT`, new). Where a name was found (email headers) is not a sort.
  The page keeps each list's filters, so the Verify and Resolve tab counts are what the filters show and change
  with them.
- **`entity_evidence`** (migration `0098_entity_evidence`): each entity's mention count, file count and
  correspondent flag per dataset, plus `visible_*` without promotional mail, counted ahead of time like
  `name_group`. Statement triggers on `mention` mark touched rows stale; `refresh_entity_evidence`
  (`repositories/entity_evidence.py`) recounts them each resolution run and, for a few stale rows, before a list
  request. `list_entities` filters (`min_mentions`, the promotional-mail filter) and sorts (`mention_count`,
  `evidence`) on it. `cipher rekey --name-groups` recounts it too.

- **Found in** dropdown on both lists (`found-in-filter.tsx`): Anywhere, Text, Email headers, Email signatures,
  Identity documents, Contacts, Tables, Calendar files, Added by an analyst. Each maps to `mention.extractor`
  values; the API takes `extractors` (entity list and Resolve queue), matched against the precounted
  `extractors` column of `entity_evidence` / `name_group` (migration `0099_found_by_extractors`, GIN-indexed;
  the Elasticsearch name-group and entity documents carry it too). After the migration run
  `cipher rekey --name-groups` per dataset.

## Data model

Migration `0095_name_group_ambiguous`: `name_group.is_ambiguous` (bool, default false) and
`name_group.ambiguity_reviewed_by` (user id; null when resolution set it). The Elasticsearch `name-groups`
documents gain `is_ambiguous` and `mention_count` (re-project them after porting).

## Files

- orchestration: new `ambiguous_names.py` (`take_apart`, `take_apart_shared_words`, `mark_ambiguous_names`);
  `resolve_entities.py` calls them (before grouping names / after the name-group recount) and skips ambiguous keys.
- datastores: `tables/name_group.py`; `repositories/mention.py` (`unresolved_name_group_page(ambiguous=,
  min_mentions=)`, `set_name_group_ambiguous`), base and Elasticsearch `mention.py`; `repositories/entity.py` and
  Elasticsearch `entity.py` (`min_mentions` on the entity list; Elasticsearch counts one evidence row).
- schemas: `entity_match.py` (`NameGroupAmbiguityRequest`), `entity.py` (`EntitySearchParameters.min_mentions`).
- api: `POST /mentions/unresolved-names/ambiguous`, `GET /mentions/unresolved-names?ambiguous=&minMentions=`,
  `POST /entities/{id}/ambiguous`.
- frontend: `ambiguous-hint.tsx`, `mention-threshold.tsx`, `components/filter-group.tsx` (new), `source-tags-toggle.tsx` (a filter row), `graph-controls.tsx` (`NumberStepper`: Up / Down keys), `entity-verify-list.tsx`,
  `name-resolution-queue.tsx`, `hooks/use-mentions.ts` (`useSetNameGroupAmbiguous`),
  `hooks/use-entity-matches.ts` (`useMarkEntityAmbiguous`), `api.ts`, `types.ts`.

## Order and checks

1. Apply the migration, port, run `cipher resolve-entities --dataset-name <ds>`.
2. `SELECT normalized_value, mention_count FROM name_group WHERE is_ambiguous;` lists the shared surnames.
3. `SELECT count(*) FROM entity_evidence WHERE is_stale;` is 0 after a resolution run.

## Gotchas

- Only alphabetic one-word names qualify (`wexley213` is a handle, not a surname).
- After porting, the migration counts every entity once (it needs `mention` unlocked: stop pipeline runs first).
