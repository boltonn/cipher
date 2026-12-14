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
- **Pipelines** `read_identity_documents.py`: `find_candidates` adds reason `tag` (user-labelled content);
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
