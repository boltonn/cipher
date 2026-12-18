# Search filter bar, Type tree, attachment and found-in filters: integration notes

**Built** 2026-12-17. How it works: [search](../search.md) (filters table), glossary **email attachment**, **found in**.

## What it adds
Every filter row (Search, Verify, Resolve) is a row of pills -- one button per filter, `Label: value ▾`, × to
clear, choices in a popover -- so a row wraps between whole filters. Search pins Type, Mentions, From, To and
Date; **Attachments**, **Found**, Language and From the data are added from `+ Filter`. Choices are plain
dropdown menus (checkbox / radio items with counts): **Type** lists groups, a group with several filetypes
opens a submenu (Documents ▸ All documents, PDF, DOCX ...); **Attachments** is "Has attachments", "No
attachments", then the same type menu ("with a PDF attached"); **Found** is top level / email attachment /
archive member, any of.
It rests on a new `file.is_attachment` flag that tells an email's real attachments from the images its
body shows inline (both are child files with `parent_id` = the email).

## Requires in the target
Email extraction that stores children with `parent_id` (`extract_emails.py` `_BlobSink`), archive
extraction (`archive member` rows), shared-content chunk search (`chunk_retrieval.py` with
`copy_label_conditions`, `exact_copy_texts`, `_text_lists`).

## API
`ChunkFilters.filetype_group` / `filetype` became lists `filetype_groups` / `filetypes` (old single keys,
snake or camel, are converted by a `mode="before"` validator, so saved searches still load);
`attachment_filetypes` added. `GET /search/filetype-facets?datasetIds=&attachments=` returns
`[{filetypeGroup, filetype, fileCount}]` (files with searchable text, or email attachments) from
`FileRepository.filetype_facets` (base, Postgres, Elasticsearch).

## Data model
`ix_file_filetype (filetype)` -- `0109_file_filetype_index.py` (single filetypes look up their groups).
`file.is_attachment boolean NOT NULL DEFAULT false` + partial index `ix_file_attachment_parent (parent_id)
WHERE is_attachment` -- `migrations/versions/0108_file_is_attachment.py`. Existing data: run
`scripts/backfill_is_attachment.py` once (re-parses only emails with children; stores nothing; matches
children to `email.attachments` by sha256 then filename).

## Files
- schemas: `ingestion/file.py` (`FileBase.is_attachment`), `content/search.py` (`FoundIn` StrEnum;
  `ChunkFilters.has_attachments`, `attachment_filetype_groups`, `found_in: list[FoundIn]`).
- datastores: `postgres/tables/file.py` (column + indexes); postgres `repositories/chunk_retrieval.py`:
  `filetype_condition` (group OR filetype, per copy and per attachment), `scope_filetype_groups` (the chunk
  pre-filter for single filetypes),
  `structure_conditions` (SQL per copy, added to `copy_label_conditions`), `structure_narrows`,
  `structure_texts` (text ids kept, or dropped when the filter keeps most files), `has_copy_filter` covers
  them, `_resolve_mention_filters` sets `_structure_texts` / `_dropped_texts`, `_text_lists` includes
  `structure_texts`, `_index_scope` drops `_dropped_texts`. ES `repositories/chunk_retrieval.py` `_filters`
  uses `structure_texts` as `terms` / `must_not`.
- orchestration: `extract_emails.py` -- `_persist_attachment(is_attachment=)` (child path in
  `email.attachments`), and corrects the flag on an existing row.
- scripts: `scripts/backfill_is_attachment.py` (new, one-time).
- frontend: `components/filter-group.tsx` is the shared kit: `FilterBar`, `FilterPill` (`menu` for dropdown-menu
  choices, else a popover for pickers/calendar/stepper; `active` for a sort order), `FilterChoice` (radio
  items), `FilterTree` (checkbox items + submenus) (+ `toggleTreeGroup`, `toggleTreeItem`, `treeSummary`),
  `FilterToggle`, `AddFilterMenu`, `ClearFilters` (the old `FilterGroup` / `FilterOptions` / `FilterSelect`
  are gone); `features/files/lib/filetype-tree.ts` (facets → tree, group/filetype labels);
  `features/files/components/filetype-group-icon.tsx` (`filetypeGroupIcon`);
  `features/search/hooks/use-filetype-facets.ts`, `api.ts` (`filetypeFacets`); `language-filter.tsx`,
  `source-filter.tsx` as pills; Verify (`entity-verify-list.tsx`), Resolve (`name-resolution-queue.tsx`),
  `mention-source-filter.tsx`, `mention-threshold.tsx` on pills;
  `features/search/types.ts` (`FoundIn`, `SearchFilters.filetypeGroups`, `filetypes`, `hasAttachments`,
  `attachmentFiletypeGroups`, `attachmentFiletypes`, `foundIn`); `components/search-filters-bar.tsx`;
  `hooks/use-search-controller.tsx` (handoffs and saved searches with the old single type);
  `components/search-scope-summary.tsx` (sentence clauses).
- docs: `search.md`, `glossary.md`.

## Config, services, dependencies
None.

## Order
1. Migration, then the backfill script. 2. Schemas + datastores. 3. `extract_emails.py`. 4. Frontend.

## Check it works
`POST /api/search/text {"query":"","filters":{"hasAttachments":true}}` returns emails with attachments;
`hasAttachments: false` plus `true` totals roughly add to the unfiltered total (a text with copies both ways
counts in both); `{"foundIn":["topLevel"]}` total is below the unfiltered one. rag: 610 / 23,113 / 23,719.

## Gotchas
- Without the backfill every email reads as having no attachments.
- Single filetypes must go through the kept-text list too (`structure_narrows`): chunk rows carry groups
  only, so otherwise "PDF" counts every document.
- `AddFilterMenu`'s `onCloseAutoFocus` is prevented, or the added pill closes as the menu returns focus.
- "Without" and "Top level" keep most files: they must go through the dropped-text list, or the total
  is counted before the per-copy check and equals the unfiltered total.
