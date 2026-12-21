# Viewers

The app is a set of viewers, each shaped to one workflow: read a file in its own format, review what the
models found on the data itself, and move between files, entities, places, dates and the graph. This doc
is the map; the data behind each viewer is in the doc it links to.

**Conventions every viewer follows:** a dialog about a box opens beside it (`besideBox`), never over it, and leaves the page undimmed. model output (proposals, scores, detections) is drawn in the
**amber** annotation colour and reviewed in place (a box an analyst drew or relabelled turns indigo; every
box layer -- faces, text regions, plates, identity-document fields -- is the one `BoxLayer`, with its label
changed from the same menu); search marks are cyan. Review happens on the data
(the text, the table, the image), never in a generic admin table. Filters commit on Enter. Lists offer
both pagination and infinite scroll. The selected datasets are shared across Entities, Events, Search
and Graph.

---

## 1. Files

| Viewer | Where | Shows |
|---|---|---|
| **File viewer** | dialog from any list, `/files/{id}` | the file in its own format, chosen by `filetype` in `features/files/components/file-viewer-content.tsx`: PDF (pages, thumbnails, search hits), DOCX, PPTX, XLSX, csv/tsv (`TabularViewer`), code and text (Shiki), email (below), image (with its **boxes**: faces, text regions and plates together; **Rotate left / right** turns the view, boxes included, without changing the file, and boxes can still be drawn and moved on a turned image; HEIC via the server's preview). Anything else, or over the preview cap (50 MB; 10 MB for text and code), offers a download. |
| **Text regions** | any OCR'd file's View: `/files/{id}`, every file preview, and the search preview (Preview + Original) | the blocks OCR read (Indra), outlined on the PDF page or image; click one to see its text, admins correct it, change its label (text, section header, table …), move / resize its box, correct its text (a box OCR left out of the file's text -- a page header or footer -- gets its own text fixed, the file's text unchanged), remove it (**Not text**), or **Draw box** around text OCR missed ([translation.md](translation.md)). Shown whenever OCR read the file, even with no blocks left. |
| **License plates** | the View of a photo `detect-plates` read plates on (same places; hidden on photos with none) | the plates, boxed on the photo (a suggestion ends in `?`); click one to correct or **Confirm** its text (links it to its plate), **Adjust box**, or **Not a plate**; **Draw plate** around one it missed on that photo. |
| **Text view** | `/files/{id}` → Text | the extracted text with mention chips: draw, relabel and delete mentions and relation labels ([entities.md](entities.md) §2). Admins can **Correct text** on OCR'd pages ([pipeline.md](pipeline.md) §6). |
| **Side panel** | `/files/{id}` | details (metadata, tags, the archive or email it was found in), text, comments. Tags shows the confirmed tags, a model's **predicted** tags at or over 50% (amber, dashed, with the score) to confirm or reject, and "Not …" labels to clear; the image card's tag popover is the same editor. |
| **File tree** | `/datasets/{id}` | folders built from `path`, so an unpacked archive opens like a folder |

## 2. Email

`EmailViewer` (`features/emails/`) renders headers with mention chips, the HTML body in a sandboxed
iframe or the plain text, and an attachment strip (true attachments only; inline images are just
children) that opens each attachment in place. An email repeated across mailboxes shows "same message as
N other copies" (the meaningful hash). The email signature button opens the review workspace for the
sender's email signature ([entities.md](entities.md) §7).

**Conversation rail.** Beside the message: the conversation's emails in date order (copies collapsed),
the open one highlighted, a click switches the message; header "Conversation · 7 emails · 4 people".
`GET /files/{id}/conversation` builds it at request time:

- from `conversation_id` (pyparse: `X-GM-THRID`, the `Thread-Index` root, else the root `Message-ID`;
  indexed on `extracted_text.metadata`);
- plus emails a header thread misses because a conversation crossed mail servers: same dataset, same
  subject once reply prefixes are stripped (`Re:` `AW:` `Отв:` `回复:` …, `pyparse.parsers.email.subjects`),
  sent within 30 days, **and** quoting or quoted by an email already in the conversation
  (`quoted_copies.py`, the test NER uses to skip quoted copies). A shared subject alone never links.
  Such a list is labelled "linked by quoted text".

Nothing is stored, so there's no backfill. Quoted blocks collapse to "Show quoted text (from Petra,
3 Mar)" in the plain-text view. On `rag`, 16 of 30 sampled orphaned replies were linked; median 40 ms per
open.

## 3. Tables

`/tables/{sha256}`: the spreadsheet with its column mapping drawn on it, where an analyst edits and
verifies the mapping before `cipher emit-tables` writes anything. Reached from the file viewer ("Open
table") or the file page ("Table view"); `?datasetId=` when the same file is in several datasets. How
columns are typed and how a verified mapping becomes mentions and edges:
[`analytics/pytabular`](../analytics/pytabular/README.md).

- **Entity bands over the headers**: each group of columns that makes one entity per row (`sender`,
  `receiver`, …) in that entity type's colour.
- **A type chip on every header**: dashed amber = model proposal not yet verified, entity colour = set
  by you or verified, ghost = `other`. A thin bar under each header shows the fit rate.
- **Clicking a chip** opens the mention-review style popover: a type search grouped by entity, the
  amber "Detected" evidence per detector, the fit rate with failing cells, and the role (which moves a
  column into another entity).
- **The toolbar**: relationship chips (`sender → Paid → receiver`; click to change the verb or switch it
  off; "+ Relationship"), "N files share this layout", and Verify.

Your edits are locked (`decision_source = user`); the rest is re-evaluated around them on the stored
sample, so feedback is instant.

## 4. Images and faces

| Viewer | Shows |
|---|---|
| `/images` | one tile per image content; CLIP text search, filters on tags / predicted tags / negative tags; **Annotate** mode labels a selection, which trains the tag heads |
| identity document review (dialog from the queue, a person's page or a file's side panel) | the page with each field boxed where it is printed (the reader's boxes amber), the fields beside it; **Draw box** then pick the field it is (e.g. a date of birth the reader missed), or click a box to move it to another field or remove it; rotates server-side so boxes stay on their values |
| `/faces` | faces by quality; triage (assign to a person, **not a face**, bulk select), upload a face to search |
| `/persons`, `/persons/{id}` | people from faces and identification; the person page is the full entity dossier plus faces and merge candidates |

## 5. Knowledge

| Viewer | Shows |
|---|---|
| `/entities` | tabs **Entities** (evidence-ranked table), **Verify** (auto-created entities), **Email signatures**, **Resolve** (name groups to decide), each with an explainer; `/entities/resolution-guide` explains the scoring ([entity-resolution.md](entity-resolution.md)) |
| `/entities/{id}` | the dossier: selectors with sent/received counts, mentions by file, related entities, faces, proposed links, merge suggestions |
| `/organizations/{id}` | org chart (parent chain, sub-organizations, locations), its people, suggestions from email signatures and email domains |
| `/locations` | MapLibre map of observed locations: clustered points, routes (lines) and areas (polygons), filtered by source, category, dates and `?entityId=` (locations seen for that entity's selectors). Clicking a route or area opens its numbered parts; zoom in or filter past the server cap |
| `/events` | month calendar (chips by category, cancelled struck through) and a table over one filter bar; a detail sheet with participants, places, provenance and **Mark verified** ([entities.md](entities.md) §5) |
| `/graph` | **Explore**: seed entities, expand neighbours, find paths, inspect edges (Sigma v3 + graphology, layout in the browser). **Communities**: opens on the community map (one bubble per community, drawn from the summary graph-analytics stored, so it loads in milliseconds at any size); click one to draw its members at their stored positions plus the outside neighbours they email most. A large community draws its 1,000 most important members, 300 outside neighbours and 10,000 heaviest edges, and the header says so. Outliers list the dataset's strongest; picking one opens its community. Admins can **Recompute**. Selectors fold into their owner by default (**Show selectors** per owner); edge types are grouped into legend layers (interaction, affiliation, identity, family, co-occurrence, places and events). |

The graph renders on the viewer's GPU (WebGL), never the server's; JSON tops out around 100k nodes.

## 6. Search and chat

`/search` (one box, then lanes), `/search/text` (emails and documents), the Ctrl/⌘+K palette and `/chat`:
[search.md](search.md) and [chat-agent.md](chat-agent.md).

## 7. Adding a viewer

- **A file format:** add a branch to `FileViewerContent` (and its data fetch in `useFileViewerData`);
  put the component in `components/viewers/` if it is generic, else in the feature folder.
- **A workflow page:** a feature folder (`features/<name>/` with `api.ts`, `types.ts` matching the
  backend schema in camelCase, `components/`, `hooks/`) and a route under `app/(app)/`. Item pages are
  keyed like their peers (tables by sha256). Add it to `lib/nav.ts` only if it is a place people start
  from.
- Reuse the shared pieces: `SearchInput`, `Autocomplete`, `ActiveFilters`, `Pagination`, `EmptyState`,
  mention chips and their popover.

## 8. Not built

Week / agenda calendar views; event places and travel arcs on the map; a whole-dataset point map for
millions of graph nodes (cosmos.gl or deck.gl over Arrow); a "+N similar" chip for repeated photos from
the stored CLIP embeddings (only if the clutter is noticed).
