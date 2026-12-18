# Content table security: integration notes

**Built** 2026-12-18. How it works: [access-control.md](../access-control.md#knowledge-postgres-row-level-security).

## What it adds
Row-level security on the remaining tables that hold content from the data, and a test that every table
is either secured or explicitly declared content-free, so data from a dataset you can't open can't reach
any response by accident.

## Requires in the target
The dataset access layer: `cipher_member` role, `cipher_scope()`, `VISIBILITY` + `policy_sql` in
`postgres/tables/access.py`, scoped sessions (`postgres/scope.py`).

## Data model
Migration `0111_secure_content_tables`: `policy_sql` on `name_group`, `entity_evidence`, `dataset_profile`,
`table_mapping` (by `dataset_id`), `contact` (by file), `comment` (by what it's on). No columns change.
Migration `0112_drop_device_message`: drops the unused `device` and Postgres `message` tables and
`contact.device_id`.

## Files
- `postgres/tables/access.py`: `_of_file`, `_COMMENT_TARGET`, six `VISIBILITY` entries, `NOT_CONTENT`.
- `migrations/versions/0111_secure_content_tables.py`, `0112_drop_device_message.py`.
- Removed: `postgres/tables/device.py`, `postgres/tables/message.py`, `schemas/content/device.py`; `device_id` from
  `ContactTable`, contact schemas and repository.
- Removed the unused Elasticsearch phone-message feature: `routes/messages.py`, `MessageDatastoreDep`, `elasticsearch/repositories/message.py`, `mappings/message.py` + `mappings/search.py`, `schemas/content/message.py`, clir's `MessageChunker` (`utils/chunk.py`, `ConversationChunkTokenized`, `preprocess_post_tokenization`, `scripts/ingest.py`), `EnrichableType.MESSAGE`, `WorkUnit.MESSAGE`; the `text_chunks` mapping takes its dimension from `CHUNK_EMBEDDING_DIMENSION`.
- `tests/test_content_tables_secured.py` (cipher-datastores).
- `docs/access-control.md` §2 table.

## Order
Code, then the migration (take a quiet moment: creating policies locks each table).

## Check it works
`uv run --no-sync pytest libs/cipher-datastores/tests/test_content_tables_secured.py`; as `cipher_member`
with `cipher.dataset_ids` set to another dataset, `SELECT count(*) FROM name_group` returns 0.

## Gotchas
- Comment types are stored as enum names (`'DATASET'`, `'FILE'`, `'IMAGE'`, `'ENTITY'`) in the policy.
- Keep `translation` out: lookups by text hash must hit rows translated for other datasets.
