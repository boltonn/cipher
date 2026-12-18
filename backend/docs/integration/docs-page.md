# Docs page and CIPHER avatar: integration notes

**Built** 2026-12-12. The page is `/docs` in the frontend.

## What it adds
The Documentation page now covers the whole current pipeline (archives, OCR engines, languages and
translation, plates, identity documents, tables, graph analytics, optional Elasticsearch / Neo4j read
models). Its Schemas section is read live from the API's OpenAPI document: a model list on the left and a
read-only field table on the right (key · type · description; objects, arrays and enums expand in place;
Fields / JSON toggle), so it can't drift from the backend. The chat shows the CIPHER avatar on its empty
state and on each assistant turn (glowing while the agent works).

## Requires in the target
FastAPI serving `/api/openapi.json` (the default when the app mounts under `/api`); the shared
`BaseModel` that serializes camelCase aliases (OpenAPI keys then match the frontend); `PageLoading`,
`PageError`, `ButtonGroup`; the `text-annotation` colour token.

## Page split (2026-12-18)
`/docs` is a short overview (header, a link card per sub-page, pipeline, architecture) and each reference
section is its own page, nested under Documentation in the sidebar: `/docs/data` (file types),
`/docs/analytics` (services), `/docs/ontology`, `/docs/tools` (chat tools), `/docs/schemas`. The resolution
terms moved to `/entities/resolution-guide` ("Words used"). The sub-page list is `NAV.help` Documentation
`children` in `lib/nav.ts`; the shared `app/(app)/docs/layout.tsx` takes its header title from it, and the
overview cards are built from it.

Each docs page ends with one slim row (`layout.tsx`): previous page, the FAQ link, next page. Analytics is grouped by
pipeline stage with a jump list; its data is `features/docs/lib/analytics.ts` (`ANALYTICS`, `STAGES`,
`SERVICES`), and the overview's stage badges link to `/docs/analytics#<service>` for every service in it.
Tools is grouped (Get oriented, Search, Read, Suggest and ask; `TOOL_GROUPS` must name every
`CHAT_TOOLS` entry). Section headings on Analytics, Tools and Ontology share `features/docs/components/section-title.tsx`. The Ontology page's `{}` schema icons (tooltip "<Model> schema"; hovering prefetches the OpenAPI document via `usePrefetchOpenApi`) open `SchemaDialog`
(`features/docs/components/schema-dialog.tsx`, reusing the exported `SchemaDetail`) instead of leaving the
page.

## Data model
None.

## Files
- frontend, new: `features/docs/lib/openapi.ts` (component → field tree, `$ref`/`anyOf`/array/map/enum,
  cycle guard, falls back to the referenced model's docstring), `features/docs/api.ts`,
  `features/docs/hooks/use-openapi.ts`, `features/docs/components/schema-table.tsx`,
  `features/docs/components/schema-browser.tsx` (`SCHEMA_GROUPS` = which models are listed),
  `components/cipher-avatar.tsx`, `public/cipher-avatar-256.webp`, `public/cipher-docs-720.webp`
  (made from the full-size PNGs with ImageMagick: `-trim -resize 256x256` / `-resize 720x720`, webp).
- frontend, changed: `app/(app)/docs/page.tsx` (pipeline, file types, analytics, architecture text;
  hand-written `SCHEMAS` / `ONTOLOGY_NODE_ATTRS` removed for `<SchemaBrowser />`; masthead image;
  `CHAT_TOOLS` (now in `app/(app)/docs/tools/page.tsx`), which must list the tools registered in
  `api/agent/core.py`),
  `features/chat/components/chat-messages.tsx` (avatar in empty state, assistant turns, thinking row).
- backend: field descriptions in `cipher-schemas` (see [fixes.md](fixes.md) 2026-12-12) and
  `api/routes/files.py` `FileText`.

## Order
1. Copy the frontend files. 2. Add `Field(description=...)` to the target's models (fields without one
   show "No description"). 3. Restart the API so OpenAPI is regenerated.

## Check it works
`/docs/schemas` lists Dataset … User; Entity's `entityType` expands to its values; JSON shows the
component schema. `/chat` shows the avatar above the example prompts.

## Gotchas
- `SCHEMA_GROUPS` names are OpenAPI component names (`DatasetPublic`, not `Dataset`); names missing from
  the document are skipped silently, so check the list after renaming a model.
- Model-output keys are coloured by name (`embedding|confidence|similarity|score|predicted`).
