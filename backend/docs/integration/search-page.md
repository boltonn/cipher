# Search page: integration notes

**Built** 2026-12-20. How it works: [search.md](../search.md) §4.

## What it adds
`/search` before a query is one box (saved and recent searches under it). The overview it used to
show moved to the dataset page. Results open the exact thing clicked, "See all" carries the whole search,
and a lane that can't apply a filter is left out.

## Requires in the target
Global search (`features/global-search`, `POST /search/overview`), dataset profiles, and text search's
`chunkSearch` handoff. No migration, no config.

## Files
- **API**: `services/global_search.py`: new `lanes_applying(filters)`; `run_overview` skips the other lanes;
  `names_person` accepts a verified person's first name, and such a query drops the Images lane.
  `repositories/search_record.py` `record`: a question asked without a parent clears its stored one.
  The entity and event lanes call `list_entities` / `list_events` with their pages' default sort (`events_by_title`
  is gone); `list_entities` forces a custom plan, as chunk search does. `NameOption.selector_type` labels identifiers by type.
  `search_assist.py` splits `read_search` (the model, saved on the record) from `assist` (name options and the
  narrower search, rebuilt per view); records saved before this are read once more.
  `GET /search/history/{id}/files` and `/places` page those lanes; `files_by_name` and `places_by_name` take
  `offset` (base, Postgres, Elasticsearch).
- **Results and start page**: `search-types.tsx` (type pills and tabs), the box's "+" menu and "Ask AI"
  (`use-photo-search.ts`, `use-ask-ai.ts`, `photo-search-dialog.tsx` for dropped photos; `use-chat-request.ts` is the
  chat page's model/key logic, shared; `AIPrompt` takes `initialDraft`), `entity-match.tsx`, two-column `overview-results.tsx`; `file-result-group.tsx`
  shows the sent date and sender, hides table markup, and a score only for semantic search.
- **Frontend, new**: `features/global-search/components/expandable-lane.tsx`, `features/global-search/components/search-start.tsx`,
  `features/datasets/components/dataset-overview.tsx`. **Deleted**: `briefing.tsx`.
- **Frontend, changed**: `handoff.ts` (`datasetIds` list, `personIds`, `faces` target, `handoffDates`; no
  `imageId`); `use-search-actions.ts` (`LanePage`); `search-layout.tsx` (type chips removed);
  `overview-results.tsx` (image viewer, event and place links); the images, faces, text, entities and
  events pages read the new handoff fields; `/events?eventId=`; `/locations?locationId=` (`useLocation`,
  `LocationsMap.initialCenter`); text search `entityGroups` filter and chip; `SearchBarShell.size`,
  `SearchInput.autoFocus`; `TimeHistogram` redrawn (axes, grid, tooltip); `use-search-actions.ts` `search` sends no parent.
- **One dataset selection**: Images, Faces, Locations and Chat (its store no longer keeps datasets) now use `useDatasetScope` like the other pages (they kept their own,
  starting at all datasets). A photo or face is cached by its content, not its filename. The Faces page says how many
  more matches the other datasets hold (`elsewhereCount`).

## Checks
`pytest api/tests/test_global_search.py`; then click one of each result type, a sender → recipient pair on a
dataset page, and See all with two datasets selected.
