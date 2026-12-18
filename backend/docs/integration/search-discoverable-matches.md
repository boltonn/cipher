# Discoverable matches ("also found in"): integration notes

**Built** 2026-12-18: keyword search, face and image similarity search, entity name search, and the graph's selected node. The page-by-page table is in access-control.md. How it works: [access-control.md](../access-control.md#2-what-belongs-to-datasets-and-how-its-enforced).

## What it adds
With **All discoverable datasets** on in the Search page's dataset picker (off by default, client state
only), after a keyword search's results render the page asks which **discoverable** datasets the reader
isn't a member of also match, and shows "Also found in *X*, which you don't have access to". Only dataset
names leave the server: never results, counts or snippets. Non-discoverable datasets are never checked.

## Requires in the target
Row-level security scoping (`postgres/scope.py`, `Scope`, `restrict_to`, `scoped` sessions),
`dataset.is_discoverable`, `DatasetAccess` (`api/deps/access.py`), and `ChunkRetrievalRepository.search_text`.

## Data model
None.

## Files
- schemas `ingestion/dataset.py`: `DiscoverableMatch`, `DiscoverableMatches`; `identity/face.py`:
  `FaceDiscoverableRequest`; `content/image.py`: `ImageDiscoverableRequest`, `DISCOVERABLE_IMAGE_SIMILARITY`.
- API `deps/access.py`: `match_discoverable(access, stores, repositories, probe)`, the one loop every
  endpoint uses (scope per dataset, end transactions, restore in `finally`).
- API routes: `faces.py` `POST /faces/search/discoverable` (faceId or embedding; floor = face-matching
  threshold), `images.py` `POST /images/search/discoverable` + `/search/image/discoverable` (upload),
  `entities.py` `GET /entities/discoverable` (declared before `/{entity_id}`; needs `query`).
- frontend `features/datasets/hooks/use-discoverable-matches.ts` (`useDiscoverableMatches`: picker toggle +
  lazy query; `useDiscoverableQuery` for a component that doesn't own the picker, e.g. `EntityBrowser`),
  `features/datasets/components/discoverable-matches-note.tsx` (`DiscoverableMatchesNote`,
  `DiscoverableMatchTile(s)`), wired in the faces/images search controllers and pages, `entity-browser.tsx`
  (`checkDiscoverable` prop) + entities page, and the graph (`restricted-connections-pills.tsx` overlay
  positioned with `useSyncExternalStore` on sigma `afterRender`; `RestrictedEvidenceNote` in `node-inspector.tsx`).
- API `deps/access.py`: `_discoverable` cache (cleared by `invalidate_access()`), `discoverable_datasets()`.
- API `routes/search.py`: `POST /search/text/discoverable` + `_match_discoverable()`: per discoverable dataset,
  end the open transaction, `restrict_to(Scope(readable={that dataset}, writable=∅))`, run `search_text`
  with `limit=1` and `filters.dataset_ids=[that dataset]` (what Elasticsearch filters on), keep the name if
  anything came back; `access.restrict()` in `finally`. No time limit: every discoverable dataset is checked, one after another (a strategy for very many is future work); the page shows "Checking discoverable datasets…" meanwhile.
- frontend `features/search/{types,api}.ts`, `hooks/use-search-controller.tsx` (`buildRequest`, `discoverableMatches`
  query enabled once results succeed, keyword mode or exact match, non-empty query),
  `components/discoverable-matches-note.tsx`, `app/(app)/search/text/page.tsx`.
- frontend `features/datasets/components/dataset-multi-select-combobox.tsx`: a top group (hidden while typing)
  with "All of my datasets" (clears the selection, every picker) and, when a `discoverableCheck` prop is
  given, "All discoverable datasets"; both have an `InfoHint`. Matched discoverable rows say "matches"; the
  trigger shows "+ 🔒" while the check is on. `dataset-select.tsx` passes `discoverableCheck` through.

## Order
Schemas, then the access helper, then the route, then the frontend.

## Check it works
As a non-member of a discoverable dataset that has text, `POST /api/search/text/discoverable {"query": "<word in it>"}`
with `X-User-Id` returns that dataset's name; as an admin it returns no datasets. Same for the face, image and entity endpoints.

## Gotchas
- The scope is read when a transaction **begins**: the probe must end the request's open transaction before
  switching scope, and restore the request's scope afterwards, or later queries run with the probe's scope.
- Semantic, hybrid and text-to-image search aren't probed: nearest-neighbour search always returns
  something and CLIP text-to-image scores have no usable floor. Face and image-to-image search use the floors above.
- A face/image probe must resolve the query embedding under the reader's own scope first: under the probe's
  scope the reader's face or image is invisible.
