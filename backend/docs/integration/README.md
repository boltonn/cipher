# Integration notes

One note per feature, written for an LLM (or a person) **porting the feature into another copy of
CIPHER that shares no git history** with this one. A feature doc (`docs/*.md`) says how the feature
works; an integration note says **what to copy, what to change, and in what order**, so the port
doesn't rely on diffs or commit ranges.

Write or update the note when a feature is built (or changes shape). A design that isn't built gets a
short note saying so and listing what its spec relies on.

## Format

```markdown
# <Feature>: integration notes

**Built** <date> (or **Design only**). How it works: [<feature doc>](../<doc>.md).

## What it adds
Two or three sentences: the user-visible change and the data it rests on.

## Requires in the target
Features, tables, services and conventions that must already exist (and what to do if they don't).

## Data model
Tables / columns / indexes added or changed, with the migration file each is in. Revision ids won't
match the target's chain: re-create each migration on the target's head, keeping its body.

## Files
Grouped by layer: schemas, datastores, orchestration/CLI, analytics, API, frontend, docs.
New files are copied whole; for changed files, say exactly what changed (function, field, route).

## Config, services, dependencies
Env vars, uv extras, model servers, ports.

## Order
Numbered steps that leave the target working after each one.

## Check it works
Commands, requests or screens that prove the port, with what you should see.

## Gotchas
Things that will silently go wrong.
```

## Notes

| Note | Status |
|---|---|
| [shared-row-deletes.md](shared-row-deletes.md) | built: a delete or per-dataset reset never removes a row another dataset holds; it detaches |
| [translation.md](translation.md) | built |
| [relationship-evidence.md](relationship-evidence.md) | built |
| [scale-architecture.md](scale-architecture.md) | design only |
| [entity-tables.md](entity-tables.md) | built |
| [vehicles-and-plates.md](vehicles-and-plates.md) | built |
| [organization-structure.md](organization-structure.md) | built |
| [embedded-images.md](embedded-images.md) | built: images inside PDF, Office and OpenDocument files as child files (`extract-images`) |
| [products-and-text-groups.md](products-and-text-groups.md) | built: product entity type; group and product labels in text, resolved one entity per name |
| [emblems.md](emblems.md) | built: logos, crests and seals found among images and assigned to organizations and clubs (`find-emblems`, `match-emblems`, `/organizations/emblems`) |
| [region-boxes.md](region-boxes.md) | built: one box layer (faces, text regions, plates, identity fields), draw / relabel / correct |
| [addresses.md](addresses.md) | built: address parser, address places, `lives_at`, `shared_address` in resolution |
| [event-from-file-tag.md](event-from-file-tag.md) | built: files tagged `event` / `travel` get an inline event form beside the file, with LLM suggestions to check |
| [identity-documents.md](identity-documents.md) | partly built (MRZ reader, Gemma pack, benchmark) |
| [chat-agent-tools.md](chat-agent-tools.md) | built |
| [file-range-serving.md](file-range-serving.md) | built |
| [docs-page.md](docs-page.md) | built |
| [filetype-selection.md](filetype-selection.md) | built: text steps read groups ± single filetypes |
| [travel-only-events.md](travel-only-events.md) | built: `extract-events --travel-only` (travel gate + prompt, `travel` tag) |
| [entity-sources.md](entity-sources.md) | built |
| [deleted-row-capture.md](deleted-row-capture.md) | built: Postgres captures deleted rows so the Elasticsearch write-through drops their documents |
| [code-summaries.md](code-summaries.md) | built: summaries of code and images (byte-keyed chunks, content key), zip-based filetypes not unpacked |
| [attachment-filters.md](attachment-filters.md) | built: filter pills (Search / Verify / Resolve), Type tree, `file.is_attachment`, Attachments / Found |
| [events-in-graph.md](events-in-graph.md) | built |
| [resolution-signal-chips.md](resolution-signal-chips.md) | built |
| [group-kinds.md](group-kinds.md) | built |
| [location-shapes.md](location-shapes.md) | built: GeoJSON shapes, location parts, location selector, `cell_tower`, map lines/areas + parts, dossier Locations |
| [chat-attachments.md](chat-attachments.md) | built: scans by OCR, read in parts, upload as a dataset |
| [merge-rules.md](merge-rules.md) | built: merge by default by rule, unmerge name group, NER counter trim |
| [ambiguous-names.md](ambiguous-names.md) | built: ambiguous name groups (Verify / Resolve), lists open on the most-mentioned |
| [contact-details.md](contact-details.md) | built: phones from mail addressed to a person, phone kind, lived-at dates, header handles |
| [organizations-scope.md](organizations-scope.md) | built: organizations list filters/table/top level, dataset scope on the org page |
| [face-match-anchors.md](face-match-anchors.md) | built: face matching from the average + varied verified faces, suggested reference photos / primary, face status by who assigned it, face card links to the person |
| [fixes.md](fixes.md) | small fixes worth porting |
| [app-frame-and-fit-pages.md](app-frame-and-fit-pages.md) | built: inset app frame, one sidebar expand item, paged lists fit the screen with the pager pinned level with the sidebar footer |
| [fastapi-lifespan-dependencies.md](fastapi-lifespan-dependencies.md) | built: FastAPI 0.168, connections + models as lifespan dependencies, one session and one transaction per request (`RequestTransactionDep`), `Annotated` route guards, `/api` router prefix |
| [model-batching.md](model-batching.md) | built: typed `@batch` replaces the Ray Serve copy; clir + setfitcv as CPU-thread → batched-model pipelines (clir queries ~20× on GPU), nerd `/infer` batched (~7×), face 2× (contiguous image) + concurrent `detect-faces` (2.7× end to end), clir retrieval LoRA merged (1.4–1.7×), `embed-text` embedder stage (59 → 102 chunks/s) |
| [search-discoverable-matches.md](search-discoverable-matches.md) | built: "also found in" discoverable datasets on Search, Faces, Images, Entities and the graph |
| [content-table-security.md](content-table-security.md) | built: row-level security on every content table + a test that no table is left undecided |
| [content-serving-access.md](content-serving-access.md) | built: access check before any file / image / face byte is served, `private` caching only, Next image optimizer limited to `public/` |
| [elasticsearch-neo4j-scope.md](elasticsearch-neo4j-scope.md) | built: Elasticsearch client enforces the request's dataset scope on every read (per-index dataset field, not-found by id), Neo4j walks checked, write-through projects unrestricted |
