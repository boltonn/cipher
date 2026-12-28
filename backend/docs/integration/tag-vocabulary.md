# Tag vocabulary: integration notes

**Built** 2026-12-12. How tags work: the `tag` rows in [glossary.md](../glossary.md) (tag, tag definition).

## What it adds
Every tag picker is a dropdown over the shared vocabulary for its target kind, each tag with a description.
A name that isn't in it opens a "New tag" dialog asking for a description before it is used. Built-in tags
can name a step: an analyst labelling content `identity_document` queues identity document reading for
every copy of the file, and that step treats the label as "this is a document". The file page shows the
identity documents read from its content.

## Requires in the target
The `tag` table and tag repository (the one write path for tags), the enrichment queue
(`PostgresEnrichmentRepository.requeue(..., create_missing=True)`), and identity documents
([identity-documents.md](identity-documents.md)) for the step and the file-page section.

## Data model
`0088_tag_definition.py`: table `tag_definition` (`id`, `target_type`, `name`, `description`, `created_by`
→ user SET NULL, `date_created`); unique index on (`target_type`, `lower(name)`). No RLS: tag names are
shared vocabulary across datasets, like `tag`.

## Files
- **Schemas** `interaction/tag.py`: `TagDefinition`, `TagDefinitionCreate`, `BUILT_IN_TAGS`, `TAG_STEPS`,
  `HAS_TEXT_TAG`, `IDENTITY_DOCUMENT_TAG` (pipelines import these instead of their own constants).
  `identity/identity_document.py`: `IdentityDocumentListParams.sha256`.
- **Datastores** `tables/tag.py`: `TagDefinitionTable` (registered in `tables/__init__.py`).
  `repositories/tag.py`: `label()` calls `queue_step()` for a user's positive label on a tag in
  `TAG_STEPS`; `queue_step` skips copies where the step already found something (`_ALREADY_FOUND`);
  `definitions()`, `define()` (409 via `EntityAlreadyExistsError`), `step_status()` (copies pending / already
  done for each step-starting tag on the content). `repositories/identity_document.py`:
  `list_documents` filters on `sha256`.
- **Pipelines** `read_identity_documents.py`: `find_candidates` gives each file its reasons: `text` (an MRZ or the
  wording of a document, kept on `extracted_text.is_identity_document_candidate`), `tag` (user-labelled content), `clip`;
  `read_file(..., is_labelled=)` keeps an image's page as a document even when the model says no.
  `ocr.py` imports `HAS_TEXT_TAG`.
- **API** `routes/tags.py`: `GET /tags/definitions?targetType=`, `POST /tags/definitions`,
  `GET /tags/steps?targetType=&targetId=` (scoped to readable datasets).
  `routes/identity_documents.py`: `sha256` query param.
- **Frontend**
  - `components/tags-input.tsx`: `suggestions` filter client-side; new `describeSuggestion`, `onCreateTag`
    (unknown names go there; "Create tag" item).
  - `features/tags/`: `types.ts` `TagDefinition(Create)`, `api.ts` `definitions` / `define`,
    new `hooks/use-tag-definitions.ts`, new `components/create-tag-dialog.tsx`;
    `components/provenance-tags-input.tsx` wires the vocabulary and the dialog; `onChange` may return the save's
    promise, and after it resolves `GET /tags/steps` decides the toast ("Queued N copies…" / "Already read…").
  - `features/files/api.ts` `useSetFileTags`, `features/images/api.ts` `useUpdateImageTags`: error toasts;
    `file-tags-editor.tsx` and `image-card.tsx` pass `mutateAsync`.
  - `features/events/`: the event sheet's own tag suggestions (`useEventTagOptions`, `eventsService.tags`) removed.
  - Tests: `libs/cipher-datastores/tests/test_tag_vocabulary.py` (database tests use the dev Postgres from `.env`, rolled back).
  - `features/identity-documents/components/`: new `identity-document-card.tsx` (shared by the person and file
    sections), new `file-identity-documents.tsx`; `types.ts` `sha256` param.
  - `features/files/components/file-side-panel.tsx`: renders `FileIdentityDocuments`.

## Config, services, dependencies
None.

## Order
1. Schemas, table + migration, repository. 2. API routes. 3. Pipeline changes. 4. Frontend.

## Check it works
- `GET /tags/definitions?targetType=content` lists `identity_document` with `step: identityDocument`.
- `uv run pytest libs/cipher-datastores/tests/test_tag_vocabulary.py` passes (rolled back).
- Tag an image `identity_document` on its file page: the toast says how many copies were queued (or that it
  was already read); `enrichment` has a PENDING `IDENTITY_DOCUMENT` row for every copy without a document. `cipher read-identity-documents` reads it.
- Type a new name in a tag field: "Create tag" opens the dialog; a duplicate name (any case) is refused.
- The file page of a read passport shows an "Identity documents" card that opens the review dialog.

## Tag icons (2026-12-15)

Described tags can carry an icon, shown beside the tag name in pickers, filters and chips (icon-only on image cards).

- Migration `0102_tag_definition_icon`: nullable `tag_definition.icon` (`String(32)`), a lucide icon name in kebab-case.
- Schemas (`interaction/tag.py`): `icon` on `TagDefinition` and `TagDefinitionCreate`; new `TagDefinitionUpdate`
  (name, target_type, icon). Built-in tags set their icon in code (`id-card`, `scan-text`, `calendar-days`).
- Repository: `definitions()` returns `icon`, `define()` stores it, new `update_definition()` (404 for built-in and
  undescribed names).
- API: `PATCH /tags/definitions` (204).
- Frontend: `features/tags/tag-icons.tsx` (curated `TAG_ICONS` map, `TagIcon`, `tagIconLookup`) and
  `components/tag-icon-picker.tsx`; `TagsInput` takes `renderTagIcon`; the "New tag" dialog has the picker; the admin
  tag-training table edits icons of described tags. Unknown icon names fall back to the plain tag icon.
- Checks: `libs/cipher-datastores/tests/test_tag_vocabulary.py` (icon round trip, built-in update refused).

## Image tag filter: is / is not + verified (2026-12-15)

Image tag filters are two lists plus one boolean instead of three lists: `tags` (is) and `negative_tags` (is not),
judged by `is_verified` (true: an analyst's label; false: unlabelled, a model score against `min_tag_score`; null:
either -- the same word and shape as the events filter). `predicted_tags` is gone. On images only people write labels
(models write `tag_scores`), so `image.tags` / `negative_tags` are the verified decisions.

- Schema (`content/image.py`): `BaseImageSearchParameters.is_verified: bool | None = None`; `min_tag_score` also
  bounds "unverified not" (score below it).
- Postgres image repository: `_tag_filters` / `_predicted_expr` read only the image row (`tag_scores`, `tags`,
  `negative_tags`) -- the old `tag`-table subquery inside an OR took ~27 s for "has X, not Y"; now ~30 ms.
  Elasticsearch mirrors it. `tag_score` sort uses `tags[0]` unless `is_verified` is true.
- New `ImageRepository.get_tags` (both stores) + `GET /images/tags`: the tags images carry (labels either way or
  scores), by name -- so the image filter never offers text tags such as `event`.
- API form dependency (`deps/postgres.py`): `isVerified` replaces `predictedTags`.
- Frontend: `features/tags/tag-filter.ts` (positive/negative, `toggledTagFilterState`, `withoutTagFilters`),
  `tag-filter-combobox.tsx` (✓ / ⊘ per row, stable order, Clear, `options`, Any · Verified · Unverified via
  `showVerified`), `useImageTags`; score sort only for unverified.
- Checks: `api/tests/test_postgres_elasticsearch_match.py` compares both stores for every `is_verified` and `get_tags` (its
  `get_session` import now comes from `cipher.api.deps.connections`).

## One tag chip and one tag filter everywhere (2026-12-15)

- `features/tags/components/tag-chips.tsx` (new): `TagChip` (icon + name, `sm`/`md`) and `TagChips` (icons from the
  vocabulary, `max` + "+N", `wrap`). Used by image cards, entity/person/organization pages, the entities and
  persons tables, person cards, the org chart, the event sheet and text search results (replacing eight
  hand-drawn `#tag` badges).
- Entities and Organizations use `TagFilterCombobox` (✓ / ⊘, no Verified switch); `tag-filter.tsx` was removed.
  Entity search takes `negative_tags` (Postgres `NOT tags ?| array`, Elasticsearch `must_not terms`).
- Create person uses `ProvenanceTagsInput` (`targetType="entity"`), like every other tag editor.

## New tag dialog: name format, similar tags, icon suggestion (2026-12-15)

- Schema (`interaction/tag.py`): `tag_name()` (lower case, non-letters/digits -> `_`); `TagDefinitionCreate.name`
  is stored through it. New `TagSimilarRequest` / `TagSimilar`.
- API (`routes/tags.py`): `POST /tags/definitions/similar` embeds `"name words: description"` with the text model
  (`encode_passages`, vectors cached per text in-process) and returns described tags at cosine >= 0.5, best 5.
  Calibrated on sample pairs: same thing in other words 0.55-0.69, unrelated <= 0.47. ~0.2-0.5 s.
- Postgres tag repository `definitions()`: counts distinct (tag, target) pairs in a subquery (1.4 s -> 0.18 s with
  0.5M `event` labels); every tag picker loads it.
- Frontend: `features/tags/tag-name.ts` (`tagName` mirrors the backend, `similarTagNames`: same words, plural, typo,
  shared 4+ letter word); `suggestTagIcon` + `ICON_KEYWORDS` in `tag-icons.tsx`; `create-tag-dialog.tsx` shows
  "Saved as", a suggested icon, and a "Similar tags" box (name matches instantly, meaning on blur, amber) with
  "Use this tag"; props `definitions` + `onChosen(name)`. `TagIconPicker` takes `suggested`.

## Tagging anywhere you annotate (2026-12-15)

- `features/tags/hooks/use-tag-chooser.tsx` (new): `useTagChooser(targetType)` resolves typed text to a vocabulary tag
  or opens the New tag dialog first; `TagOption` lists a tag with icon + description. Used by the image bulk
  "Tag" bar (`image-selection-bar.tsx`) and the Annotate bar (`image-annotate-bar.tsx`), which took free text.
- `features/tags/components/entity-tags.tsx` (new): chips + "Add tags"/"Edit tags" popover with
  `ProvenanceTagsInput`, saving immediately; on the entity, organization and person pages.
- `components/ui/dialog.tsx` `DialogTitle` owns the small all-caps title style; per-dialog title classes were
  removed (titles that show a file name / subject add `normal-case`).

## One table of every tag (2026-12-15)

- Migration `0103_tag_registry`: `tag_definition.description` nullable, new `date_updated`; seeds the built-in tags
  (name, description, icon) and backfills one row per distinct `(target_type, tag)` in `tag`.
- Table `tag_definition` = every tag per target type. Postgres tag repository `_register()` inserts a row
  (`ON CONFLICT DO NOTHING`) whenever `label()` (creator = the person for a user label), `score()` or
  `replace_scores()` applies a tag. `definitions()` reads only these rows (+ code overlay for built-ins) with live
  counts. `define()` describes a new tag or an in-use undescribed one (409 only for built-in / already described);
  `update_definition()` sets the icon of any non-built-in tag.
- Frontend: the admin tag table offers the icon picker for any non-built-in tag; the New tag dialog describes an
  undescribed in-use name instead of refusing it.
- Check: `SELECT target_type, name, description IS NOT NULL, created_by, date_updated FROM tag_definition`.

## Predicted tags in the tag editors (2026-12-18)

The tag editor showed only confirmed tags, so an image the search matched through a model's prediction
(e.g. `identity_document` 64%) looked untagged in the file panel and the editor offered to add the tag
again. Frontend only, no backend change:

- `features/tags/components/provenance-tags-input.tsx`: new optional props `tagScores`, `negativeTags`,
  `onLabel(tag, "positive" | "negative" | null)`. With `onLabel` it draws unlabelled scores at or over
  `DEFAULT_MIN_TAG_SCORE` as amber dashed chips (score, confirm, reject) and negative labels as
  "Not …" chips (clear), and leaves both out of the add-a-tag dropdown.
- `features/tags/tag-filter.ts`: `DEFAULT_MIN_TAG_SCORE = 0.5` (the backend's `min_tag_score`), used by
  the image filter panel too.
- `features/files/api.ts`: `filesService.toggleTag` (`PATCH /files/{id}/tag`) and `useLabelFileTag`
  (`null` clears a negative by toggling it); `features/files/components/file-tags-editor.tsx` passes them.
- `features/images/api.ts`: `useLabelImageTag` (`POST /images/annotate` with one id);
  `features/images/components/image-card.tsx` passes it to the tag popover.
- Filter wording: the tag filter summary says "· verified or predicted" / "· verified" / "· predicted",
  and the score stepper is "Predicted at least".

Check: a file with an unlabelled score ≥ 0.5 shows it under "Predicted by a model, not yet checked";
confirm moves it into the tags, reject shows "Not …", clearing that brings the prediction back.
Gotcha: write test scores with `set_tag_scores` (the `tag` table); writing `file.tag_scores` directly is
overwritten from `tag` on the next label.

## Blank images (2026-12-20)

Flat images (one colour, or fully transparent) are tagged `blank`, skipped by the image models and hidden from
image search by default. Migration `0120_blank_tag_definition.py` seeds the tag's description and icon.

- **Schemas** `interaction/tag.py`: `BLANK_TAG` and its built-in definition. `content/image.py`:
  `BaseImageSearchParameters.hides_blank` (true unless `tags` has `blank`).
- **Datastores** `repositories/image.py` (Postgres and Elasticsearch): leave out images tagged `blank` when `hides_blank`.
- **Pipelines** new `blank_images.py` (`is_flat`, `tag_blank_images`, `blank_labels`). `embed_images.py` and
  `detect_faces.py` tag blank images and mark them SKIPPED ("blank image"); `embed-images` still stores their size, EXIF
  and location. `ocr.py` doesn't queue them. `image_heads.py` and the admin tag-training list leave the tag out.
- **Frontend** `features/tags/tag-icons.tsx`: `square-dashed`.
- **Existing images**: only new runs tag. For images already embedded, run `is_flat` over each stored image once and pass
  the results to `tag_blank_images`.
- **Check**: `pytest libs/cipher-orchestration/tests/test_blank_images.py`; a plain white image is missing from /images until the
  `blank` tag is filtered for, and an image labelled not `blank` is embedded as usual.
