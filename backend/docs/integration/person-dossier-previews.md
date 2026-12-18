# Person dossier previews: integration notes

**Built** 2026-12-14. How it works: the person page (`/persons/[id]`) is a preview of everything known about a
person; each section shows a page of it and pages from the server.

## What it adds
Every section of the person page pages instead of dumping or capping its list: faces (6, one row), identity
documents (3, one row), selectors / events / names (5), connections (12 chips). Connections are the person's
non-selector neighbours (selectors have their own section), so the two no longer overlap. Selector icons have a
tooltip naming the kind (passport, email, ...). The small 2-hop graph is gone from the person page ("Open in
graph" links to `/graph`). The identity header shows sex, date of birth, place of birth and nationality as labelled
tiles that also hold what the data says (see [identity-documents.md](identity-documents.md), "Person place of
birth + nationalities"); aliases show four chips and "+N more".

## Requires in the target
`GET /entities/{id}/related`, the entity profile, `GET /faces/search` (personId, page), `GET /identity-documents`
(personId, page, limit), `GET /events` (participantEntityIds, page, limit), the compact `Pagination` component.

## Data model
None.

## Files
- schemas `graph/entity.py`: `RelatedEntitySearchParameters.exclude_entity_type`; new
  `PaginatedLinkedSelectorsResponse` (`data: list[EntitySummary]`, `selector_mentions: list[SelectorMention]`).
  `SelectorMention.sources: list[SelectorSource]` (`extractor`, `file_count`, `file_id` + `focus_offset` when one
  file) replaces the old `text_count` / `pattern_count`.
- datastores: abstract `EntityRepository.list_selectors(entity_id, *, page, limit)`; Postgres (`list_related`
  with `entity_type=selector`, sorted by name, + `_selector_mention_counts`) and Elasticsearch (`list_related` +
  `_selector_mentions`). Both `list_related` implementations honour `exclude_entity_type`. Sources: Postgres
  `_selector_sources` (per value and extractor, a text counted once through its earliest copy), Elasticsearch an
  `extractor` terms agg with `search.source` cardinality + `_selector_source`.
- API `routes/entities.py`: `GET /entities/{id}/selectors?page&limit`; `/related` takes `excludeEntityType`.
- tests `api/tests/test_postgres_elasticsearch_match.py`: `list_selectors` and an `exclude_entity_type` case in the dossier
  parity test.
- frontend: `hooks/use-client-page.ts` (new: `PREVIEW_PAGE_SIZE`, `useClientPage` for lists loaded whole, e.g.
  names); `useEntitySelectorsPage`, `useEntityRelatedPage` (`hooks/use-entities.ts`) with `getSelectors` /
  `excludeEntityType` in `api.ts`; `usePersonFaces(personId, page)` is now a paged `useQuery`; pagers in
  `person-identity-documents.tsx`, `person-events-section.tsx`, `entity-names-panel.tsx`, `entity-faces.tsx`;
  selector kind tooltip in `entity-selectors.tsx`, whose rows show one chip per source labelled like the Sources
  section (`extractorLabel` from `entity-sources.tsx`): one file opens it at the evidence, more open a text search
  (`mentionSearchHref(value, null, { inText: true })`, URL `mentionWhere=text`) or the selector's `#sources`;
  `entity-selectors-panel.tsx` (entity dossier) uses the same paged `/selectors` endpoint; `selector-mentions.tsx`
  and `useSelectorMentions` removed; `AttributeField` tiles in `entity-attribute-values.tsx`
  (replaces the "From the data" section); person page wiring in `app/(app)/persons/[id]/page.tsx`.
- mini graph: `entity-graph-canvas.tsx` draws node icons with `GRAPH_PROGRAMS` from `features/graph/lib/graph-programs.ts`
  and `build-graph.ts` sets each node's `icon` (still used on the entity, organization and event pages).

## Order and checks
Backend first (schema, datastores, route), restart the API, then the frontend. Check: a person with more than 5
selectors shows "1–5 of N" and pages; a selector found once in text and on two ID documents shows "Pattern in
text 1" (opens the file) and "ID document 2"; Connections lists no selectors and its count matches the pager total.
