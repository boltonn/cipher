# Entity sources: integration notes

**Built** 2026-12-13. How it works: the "Sources" section of the entity, person and organization pages.

## What it adds
Replaces the dossier "Find in text" button, which only searched text chunks and so came back empty for
anything found outside prose (email headers, ID documents, plates, contact cards, structured email
signatures). The page now lists every file holding evidence for the entity -- one row per file, labelled
with what found it -- and each row opens the file, at the first text span when there is one.

## Requires in the target
`mention` rows with `file_id` for every extractor (headers, iddoc, alpr, signature, contacts, NER,
selectors); `extracted_text.metadata` `title` / `date_sent` / `date_content_created`; the file page's
`?focus=<offset>&from=<href>` params.

## Data model
None. Reads `mention` (index on `entity_id` leading, e.g. `ix_mention_entity_attribute`), `file`,
`extracted_text`.

## Files
- schemas `libs/cipher-schemas/.../graph/mention.py`: new `EntitySourceFile`, `PaginatedEntitySourceFilesResponse`
  (named `...File` because `ontology.EntitySource` already exists).
- datastores: abstract `MentionRepository.entity_sources(entity_id, *, dataset_ids, page, limit)` in
  `base/mention.py`; Postgres (one grouped SQL, `CONTENT_DATE_SQL` desc, file id tiebreak) and
  Elasticsearch (composite agg on `file_id` + `mget` of `cipher-texts` metadata, same order) implementations.
- API `routes/entities.py`: `GET /entities/{id}/sources?limit&page`, scoped with `access.scope(None)`.
- tests `api/tests/test_postgres_elasticsearch_match.py`: `entity_sources` added to `test_mentions` parity.
- frontend: `features/entities/components/entity-sources.tsx` (new: `EntitySourcesSection`,
  `useEntitySourceTotal`, extractor → label map, AI/ML extractors in the annotation color);
  `getSources` in `api.ts`; `useEntitySources` in `hooks/use-entities.ts`; types in `types.ts`.
  Entity, person and organization pages: "Find in text" → "Sources" (`#sources`), the Files stat → "Sources"
  (count from the list), and "Search text" kept as a section action only when the profile has text or
  pattern mentions.

## Order
1. Schemas, then datastores, then the route. 2. Frontend files. 3. Pages.

## Check it works
`GET /entities/<an email-address selector id>/sources?limit=2` returns rows with `extractors: ["email_headers"]`;
the selector's page shows the same files under Sources and each row opens the email. An ID-document-only
entity lists its document/image files with "ID document".

## Gotchas
- `extractors` are raw strings (`email_headers`), not camelized; the label map keys on them.
- Postgres sorts by the content date as text, the same as Elasticsearch -- keep both on the same string.
