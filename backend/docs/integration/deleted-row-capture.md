# Deleted-row capture for the search read model: integration notes

**Built** 2026-12-18. How it works: [datastores.md §2](../datastores.md) ("After every API write").

## What it adds
When repositories are on Elasticsearch, every row an API request deletes from a table an index is built from
now removes its document before the response: raw SQL deletes, deletes inside trigger functions (dataset
detach) and `ON DELETE CASCADE` included. Before, only ORM deletes and `delete(Table)` statements were
caught, and raw SQL writes didn't even mark their tables changed. Also: Postgres-vs-Elasticsearch parity
tests skip (instead of erroring) when Elasticsearch is down.

## Requires in the target
The Elasticsearch read model with `write_through.py` (`track_changes` / `project_changes`) and `PROJECTIONS`.

## Data model
`0116_capture_deleted_rows`: functions `cipher_capture_deleted()` (row trigger, `SECURITY DEFINER`, writes
`pg_temp.cipher_deleted_rows`, created on first use, `ON COMMIT DELETE ROWS`) and `cipher_take_deleted_rows()`
(reads and clears it); trigger `cipher_capture_deleted` on every table in `CAPTURED_DELETES`, firing only
`WHEN current_setting('cipher.capture_deletes', true) = 'on'`.

## Files
- `libs/cipher-datastores/src/cipher/datastores/postgres/deletions.py` (new): `CAPTURED_DELETES` (table -> document
  key column), the two functions, `capture_trigger_sql`, `TAKE_DELETED_SQL`, `CAPTURE_SETTING`.
- `elasticsearch/write_through.py`: `after_begin` sets the capture setting; `before_commit` and
  `after_flush_postexec` take the captured rows; raw SQL (`TextClause`) marks the tables it writes; the old
  pre-select of Core delete ids and ORM delete tracking are gone; over `RECONCILE_OVER` (10,000) deleted rows of
  one table, `project_changes` reconciles that index.
- `tests/test_deleted_rows_captured.py` (new): every index built from one table's rows is in `CAPTURED_DELETES`.
- `api/tests/test_postgres_elasticsearch_match.py`: skips when the client can't connect.

## Order
Migration, then the module and write-through, then restart the API.

## Check it works
`pytest libs/cipher-datastores/tests/test_deleted_rows_captured.py`. With a projecting session: a raw
`DELETE FROM file ...` leaves `("file", id)` in the session's deleted rows; deleting a dataset captures its files.

## Gotchas
- A new index built from a table needs that table in `CAPTURED_DELETES` and a migration creating its trigger
  (the test fails until it is listed).
- Derived indices (keys that aren't a table's column: emails, name groups, signatures) aren't covered.
