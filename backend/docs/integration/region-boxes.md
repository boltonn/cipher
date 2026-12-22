# Region boxes (draw, relabel, correct): integration notes

**Built** 2026-12-18. How it works: [viewers.md](../viewers.md) §1 (Text regions, Plates) and §4 (identity
document review), [glossary.md](../glossary.md) **box**.

## What it adds

Every box on a page or photo is a labelled region that a model read (amber) or an analyst drew or
relabelled (indigo), shown by one overlay and corrected the same way, object-detection style:

- **Text regions** (OCR blocks): relabel a block from the OCR engine's block types (text, section header,
  table …) as well as move it, remove it, or draw one OCR missed.
- **License plates** (the toggle shows only on a photo with plates read on it): plate reads boxed on the photo; correct or confirm the text (links it to its
  `license_plate` selector), adjust the box, **Not a plate**, or **Draw plate** where the model missed one.
- **Identity documents**: each field boxed where it is printed. The reader boxes what it read from the
  OCR lines; an analyst draws a box and picks the field (a missed date of birth), moves a box to another
  field, or removes it.

Faces, text regions and plates now show together on a photo. Boxes are stored with what they describe:
`extracted_text.layout`, `identity_document.fields[*].box`, `mention.bounding_box`. There is no new table.

## Requires in the target

- [translation.md](translation.md): OCR text regions (`PageBlock`, `useTextRegions`, block add / remove).
- [identity-documents.md](identity-documents.md): `identity_document` with its `fields` JSONB and the review
  dialog.
- [vehicles-and-plates.md](vehicles-and-plates.md): plate mentions (`MentionedType.IMAGE`, `bounding_box`
  `{x, y, width, height}`).
- Face boxes over images (`FaceImageWithOverlay`, `useContainRect`).

## Data model

There are no migrations. JSON shapes grow:

- `DocumentField.box` (a `BoundingBox`, optional, normalized to the page shown upright) inside
  `identity_document.fields`.
- `PageBlock.label` may be set by an analyst. It is one of `PAGE_BLOCK_LABELS`
  (`schemas/content/layout.py`, the engine's block classes).

## Files

**Schemas**
- `content/layout.py`: `PAGE_BLOCK_LABELS`.
- `content/text_correction.py`: `PageBlockBoxRequest` becomes `PageBlockUpdate` (`box` and/or `label`;
  validated).
- `identity/identity_document.py`:
  - `DocumentField.box`;
  - `IdentityDocumentCorrection.boxes` (`dict[field, BoundingBox | None]`, where None removes a box);
  - `IdentityDocumentPublic.page_turn`.
- `graph/mention.py`: `MentionUpdate.bounding_box`.

**Datastores**
- `repositories/identity_document.py` `correct`: the changed fields and the boxed fields become
  `source: user`; a corrected value keeps its box unless a new one is sent.
- `repositories/mention.py`: `bounding_box` joins `_LABEL_FIELDS`, so moving a plate's box makes it
  `manual`.

**Orchestration and analytics**
- `correct_text.py`: `correct_block_box` becomes `correct_block(…, box=None, label=None)`.
- `read_identity_documents.py`:
  - `_ocr_page` returns the OCR lines;
  - `PageReading.lines`;
  - `box_fields` (the tightest printed line holding a value, or two neighbours on one row; dates tried in
    their printed forms; MRZ lines and values under 4 characters skipped);
  - `build_document` calls `box_fields`.
- `detect_plates.py`:
  - photos are opened upright (`ImageOps.exif_transpose`), so plate boxes match face boxes;
  - `_already_read` checks for any `license_plate` mention on the image, so an analyst's edits don't
    bring back duplicates.

**API**
- `PUT /files/{id}/text/blocks/{index}` takes `PageBlockUpdate`.
- `POST /mentions` and `PATCH /mentions/{id}` (when `surfaceText` is sent): an image selector mention
  (a plate) is linked to its selector entity (`_link_image_selector`, via `get_or_create_selector`). A
  value pyselectors refuses stays unresolved.
- `/identity-documents/{id}…`: every route's document carries `pageTurn`. `GET …/image` takes
  `turn` (0/90/180/270, counter-clockwise; the default is upright by the portrait).

**Frontend**
- New `components/box-layer.tsx`:
  - `NormalizedBox`, `LayerBox`, `BoxLayer` (stacked layers; only boxes take the pointer), with drawing,
    editing and a per-box `toolbar`;
  - `BoxLabelMenu` (radio dropdown), `BoxedImage`, `turnBox`, `fromXywh` / `toXywh`.
- `features/files/types.ts`: re-exports `NormalizedBox`; adds `PAGE_BLOCK_LABELS`, `PageBlockUpdate`.
- `features/files/api.ts`: `correctBlock`, and `useCorrectBlock` (was `useCorrectBlockBox`).
- `features/files/components/page-blocks.tsx`: built on `BoxLayer`; `blockLabel`; label menu in
  `PageBlockDialog`.
- `features/files/components/file-viewer-content.tsx`: an analysed image renders `ImageViewerContent`
  with `layers` (text regions plus `imageLayers`).
- `features/files/components/file-workspace.tsx` and `features/search/components/preview-pane.tsx`: add
  the `usePlateRegions` controls, layer and dialogs.
- `features/faces/components/face-image-overlay.tsx`: `children` placed over the image's displayed
  rectangle.
- `features/images/components/image-viewer-content.tsx`: `layers`.
- New `features/plates/components/plate-regions.tsx`: `usePlateRegions`, `PlateDialog`,
  `NewPlateDialog`.
- `features/entities/types.ts`: `boundingBox` on the mention create and update payloads.
- `features/identity-documents/`:
  - `types.ts`: `DocumentField.box`, `boxes`, `pageTurn`;
  - `api.ts`: `imageUrl(id, max, turn)`;
  - `components/identity-document-dialog.tsx`: `BoxedImage` and `BoxLayer`, a **Draw box** toggle,
    "Which field?" on a drawn box, a label menu and remove on a selected box, the field input linked to
    its box, rotation by `turn`.

## Config, services, dependencies

None new.

## Order

1. Schemas, then the datastores and orchestration changes.
2. Run the tests in the next section.
3. The API changes, then restart the API.
4. Frontend: `box-layer.tsx` first, then page-blocks, the face overlay, the image viewer and
   file-viewer-content, then plates, then the identity dialog.

## Check it works

- `pytest libs/cipher-orchestration/tests/test_identity_document_boxes.py
  libs/cipher-orchestration/tests/test_ocr_layout.py analytics/pyocr/tests/test_pages.py`.
- On a test dataset with a fake photo of a car:
  1. **Plates** → **Draw plate** around it, type it. A `manual` mention is created, linked to a
     `license_plate` entity.
  2. **Adjust box** moves it.
  3. **Not a plate** deletes it.
- On a fake identity card: the reader's boxes sit on the printed values. **Draw box** around a missed
  date, then pick **Date of birth** and type it. After saving, `fields.date_of_birth` is `source: user`
  with the box. Rotating keeps the boxes on their values.
- On an OCR'd file: **Text regions**, click a block, pick another label. Its `layout[i].label` changes
  and `is_corrected` is set.

## Gotchas

- Boxes are in the page's **upright** orientation (EXIF applied; OCR already did this in `pyocr.pages._fit`).
  Plates read before this change on EXIF-rotated photos keep their old (sideways) boxes until read again.
- `GET …/image?turn=` must be an `int` with `multiple_of=90`: a `Literal[0, 90, …]` query refuses `"0"`.
- Identity boxes are shown on the turned image by mapping them (`turnBox`). Don't rotate the image with
  CSS: drawing on a CSS-rotated element gets its pointer maths wrong.
- Relabelling a block changes only its label; its text (a heading's `##`) stays as read.

## Box text and dialog placement (2026-12-18, later)

- `ocr._locate_blocks` matches a block's words across `_WORD_GAP = r"[\s|:\-]+"`, so a block in a pipe table
  gets offsets. Existing data was repaired once by a throwaway script (searching each unplaced block between
  its placed neighbours): 248 of 1,009 unplaced blocks placed. On a port, re-OCR or run the same search.
- `PageBlockUpdate.text` and `correct_block(…, block_text=)`: the text of a block with **no** offsets (a page
  header or footer OCR left out of the file's text) is replaced, its lines become one line over the box;
  422 for a block in the text (that goes through the text correction). `PageBlockDialog` (12-21) edits box and
  text in one go: for admins the clicked block's box gets drag handles at once (`BoxEditing.onChange`, no
  buttons on the page; the dialog is non-modal and ignores clicks inside `[data-box-layer]`), **Edit text**
  swaps the highlighted text (`EntityMentionText` with `range`) for a textarea, and one **Save** sends a text
  change (in-text: `correctText` dry run → `CorrectionReviewDialog` → save; else `PageBlockUpdate.text`) then
  the box (`PageBlockUpdate.box`). `BoxEditing.onSave` is optional; plates and emblems still use it.
- `besideBox(anchor, width)` and `BESIDE_BOX_OVERLAY` in `components/box-layer.tsx`; `LayerBox.onSelect` and
  `BoxDrawing.onDraw` now pass the box's screen rectangle; `DialogContent` takes `overlayClassName`. The
  text-region and plate dialogs open beside their box (right, left, then below / above) with the page undimmed.

## Rotating the image view (2026-12-18, later)

- `ImageViewerContent` has **Rotate left / right** (top-left of the image); the turn is view-only and resets for
  each image. `FaceImageWithOverlay` takes `turn` (clockwise degrees): it fits the turned image to the frame and
  puts the image, the face boxes (now placed in percentages) and the `children` layers on one stage turned by CSS.
- `components/box-layer.tsx`: `BoxTurnContext` (provided by that stage) and `unturned()`. Drawing and
  dragging map the pointer back to the upright page, so boxes drawn on a turned image are stored upright;
  a drawn box's dialog anchor is the preview element's on-screen rectangle.
