# Emblems

**Built 2026-12-20** except photo detection (§3.3, §7.5): current state in [../emblems.md](../emblems.md). Logos, crests, seals, insignia, patches and flags that identify an **organization** or a
**club** group, found in images and in the images embedded in documents. Built 2026-12-20: step 1 of §7,
embedded images as files (`cipher extract-images`, [integration/embedded-images.md](../integration/embedded-images.md)),
including doc / ppt / xls and EMF / WMF. The rest is design; §8 is the survey of `rag` it rests on.

| Decision | Answer (2026-12-20) |
|---|---|
| Term | **emblem**: one mark in one image (a box, or the whole image). Kinds (logo, crest, seal, patch, flag) are tags, not an enum |
| Owners | `organization` entities and `group` entities of kind `club` |
| Embedded document images | extracted as child files of PDF / docx / pptx / xlsx, like email inline images |
| Legacy Office files | `.doc` / `.ppt` / `.xls` too. kreuzberg reads their text but returns **no images** (0 from 54 files, though 16 hold pictures), so pyparse reads their picture records itself (`olefile`) |
| EMF / WMF | the embedded bitmap pulled out in Python when there is one; LibreOffice headless (`soffice`) only for vector-only metafiles |
| Unidentified emblems | a review list of clusters with **Create organization**, not unnamed organizations (§5) |

---

## 1. Where it fits

An emblem is modelled like a **face**, not like an entity or a selector:

| | Face (built) | Emblem |
|---|---|---|
| One sighting: box in one image (sha256), embedding | `face` | `emblem` |
| Who it identifies | person (`face.person_id`) | organization or club (`emblem.entity_id`) |
| Proposed, awaiting review | `face_match` | `emblem_match` |
| Reference images / avatar | `is_representative` / `is_primary` | same |
| False detection | `date_rejected`, look-alikes auto-rejected | same ("not an emblem") |

Ruled out:

- **A column on the organization** (`logo_image_id`): logos change over time, every unit has its own
  crest, subsidiaries share a parent's brand, and photos need boxes.
- **A selector type**: selectors are unique on an exact normalized value; emblems match by similarity.
- **An `emblem` entity type**: a node that only stands for an organization. Same things merge, they are
  not linked.
- **A `mention` only**: mentions are keyed on text. They *are* the right record for an emblem's
  **wordmark**: OCR of the emblem gives an `organization.name` image mention, boxed on the emblem, that
  resolves `by_name_match` (§4).

## 2. Tables

```
emblem                         -- content, keyed to image content like face (VISIBILITY, RLS)
  id, image_id → image.id (sha256), dataset_ids
  bounding_box JSONB           -- normalized, upright; the full image for a logo file
  detector_model, detection_confidence
  embedding vector(512), embedding_model
  entity_id → entity.id NULL   -- organization or club group (ontology.EMBLEM_OWNER_TYPES)
  assignment_method, assignment_confidence
  is_representative, is_primary
  date_rejected, rejection_method, rejection_confidence
  date_created, date_updated

emblem_match                   -- ReviewableMixin, like face_match
  emblem_id, entity_id, similarity_score, match_method
```

Shared rather than copied: `face_anchors` generalized over any embedding, `repoint_entity_references`
moves emblems on merge, `box-layer.tsx` draws them. Whether an *image* is an emblem at all is an image
**tag** (`emblem`, a tag score from the gate, §3), so labelling uses the existing annotate / tag-head
loop; the `emblem` row exists once it is boxed or assigned.

Access: emblem rows are dataset content; the assignment to an entity is knowledge. An organization
whose emblems are only in datasets the reader can't see shows them as restricted evidence, and its
avatar is never drawn from such a dataset.

## 3. Finding emblems

**Documents first.** A logo in a PDF or Office file is usually its own embedded image, so nothing has to
be detected, and the same bytes recur across every document from one issuer (dedupe by sha256).

1. **Extraction** (pyparse, not kreuzberg: kreuzberg gives no placement and no legacy images):
   - OOXML `*/media/*`, with the part that uses each image (header, footer, slide master / layout, body,
     slide, sheet drawing) as its found-at `path`;
   - PDF image objects (pypdfium2, already a pyparse dependency) with page and position;
   - `.doc` / `.ppt` / `.xls` picture records (BLIPs) from the OLE streams (`Data`, `Pictures`, the
     workbook's drawing group). PNG / JPEG / DIB are stored as is; EMF / WMF / PICT are deflated.

   Flat images, 1-bit masks (text stored as image fragments) and images under 32 px (bullets, icons) are not kept.
   EMF / WMF become PNG: the bitmap inside the metafile when it has one (pure Python), else LibreOffice
   headless with the page trimmed to the drawing. `soffice` is a stage requirement (missing = an error
   naming it); it is packaged on Ubuntu and in Rocky / RHEL 9 AppStream (deprecated there, dropped in
   RHEL 10, so the bitmap path matters). JPEG XR (`.wdp`) is skipped with a warning.
2. **Gate**: CLIP zero-shot "is a logo / emblem / crest / seal" plus three rules: shortest side ≥ 32 px,
   aspect ≤ 6, more than two colours (§8). Scores go to `image.tag_scores["emblem"]`. Once analysts have
   labelled enough, an `emblem` tag head replaces the zero-shot prompt.
3. **Photos** (later): an open-vocabulary detector with vendored weights, gated the same way, for
   patches, flags, vehicle markings and signs.

## 4. Naming the organization

Most logos carry their name. **OCR of the emblem** produces an `organization.name` image mention with the
emblem's box, resolved by the existing name matching, so naming needs no new resolution code.

Not reliable on its own:

- **The sender's domain.** In a personal mailbox the logo belongs to the document's *issuer*, not to whoever
  forwarded it (§8: almost every candidate had the one sender domain).
- **`docProps/app.xml` Company**: rare (15 of 504 documents).

Marks with no text (crests, mascots, symbols) are matched by appearance: crop embedding against each
owner's anchors → pending `emblem_match`, never auto-assigned. Exact bytes (sha256) and a perceptual hash
(same logo resized or re-encoded) may assign automatically, since an analyst already assigned that image.

## 5. What an emblem proves

An emblem shows that an organization **appears** in an image; it never creates an edge by itself.

- **Evidence**: "seen in N images" on the organization, rolled up over sub-organizations like its people.
- **Suggestions only** (`entity_relationship_candidate`, method `emblem`):
  - a patch boxed on a person's torso below a face assigned to them → `member_of` / `employed_by`;
  - a logo on a building or vehicle → `located_in` / `uses`, weak.
- **Third-party marks** (app-store badges, social icons, regulatory marks such as Equal Housing) are
  "not an emblem of interest": rejected, and look-alikes auto-rejected as faces are.
- **Units**: assign to the most specific unit. A battalion crest reuses its division's design, another
  reason similarity only proposes.

**Unidentified emblems:** a review list of clusters ("seen in 14 images") with **Create
organization** from a cluster, not unnamed organizations. An unnamed organization has nothing to carry
until it is named, while an unnamed person carries `appears_in_photo_with`. The one query that needs an
unknown mark ("which identified people wear this patch") runs on `emblem` rows without an entity.

## 6. Risks

- Brands and icons are everywhere; the value is in rare marks.
- Repeated **charts** look like logos by recurrence: drafts of one report repeat the same figure. Recurrence
  is a ranking signal, never a decision.
- Vector logos in PDFs (drawn paths, not images) and scanned letterheads need page rendering and a crop.
- EMF / WMF images in Office files need rasterizing before CLIP or OCR (5 of 247 in `rag`, each wrapping a
  bitmap; LibreOffice rendered them in ~1 s each, onto a full page that has to be trimmed).

## 7. Order of work

1. **Built.** Embedded image extraction from PDF / docx / pptx / xlsx as child files. Useful on its own: the image
   steps (embedding, faces, OCR, identity documents) then cover document images.
2. The `emblem` tag gate (zero-shot + rules), the `emblem` table, OCR → name mention, organization and
   club avatars, the review list.
3. **Built with 1.** Legacy `.doc` / `.ppt` / `.xls` image extraction (OLE picture records) and EMF / WMF conversion.
4. Perceptual hash and appearance matching with anchors and `emblem_match`.
5. Photo detection and patch-on-person suggestions, if 1–4 show it is worth it.

## 8. Survey of `rag` (2026-12-20)

Read-only scratch run over `rag`'s PDF / docx / pptx / xlsx files (legacy formats counted separately below). Labels are
one reviewer's on 153 candidates (all 103 recurring + 50 sampled single-document ones).

| Measurement | Result |
|---|---|
| Documents read / with embedded images | 504 / 349 (2 unreadable) |
| Image uses / distinct images | 4,933 / 3,128 (none currently seen as images) |
| Flat or under 16 px | 863 |
| Candidates (in 2+ documents, or at a page top / header / footer / slide master) | 482 |
| Recurring (2+ documents) that are emblems | 51 / 103 (~50%) |
| Single-document page-top images that are emblems | 8 / 50 (~16%) |
| Placed in header / footer / slide master | 2 images |
| Candidates with a `Company` property | 4 |
| CLIP zero-shot, threshold 0.5 | precision 0.57, recall 0.98 |
| **CLIP zero-shot + size / aspect / colour rules** | **precision 0.82, recall 0.85** |
| Legacy files holding pictures (kreuzberg images) | `.doc` 9 / 40 (0), `.ppt` 6 / 6 (0), `.xls` 1 / 8 (0) |
| Office media by format | PNG 201, JPEG 40, EMF 5, JPEG XR 1 |

The rules' misses are wide wordmark strips (aspect > 6); the remaining false positives are icons and
regulatory marks. Most emblems found carry readable text, which is why naming goes through OCR (§4).
