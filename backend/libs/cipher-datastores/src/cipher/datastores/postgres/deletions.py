"""Deleted rows the search read model must drop, captured by Postgres itself.

Rows can go by raw SQL, inside trigger functions or by `ON DELETE CASCADE`, none of which the ORM sees. A row
trigger on every table an index is built from records the deleted row's document key in a temporary table, but
only in transactions that set `cipher.capture_deletes` (the API's projecting sessions): pipelines pay one cheap
`WHEN` check per deleted row. `TAKE_DELETED_SQL` reads and clears what the transaction recorded.
"""

CAPTURE_SETTING = "cipher.capture_deletes"

# table -> the column its index documents are keyed by
CAPTURED_DELETES: dict[str, str] = {
    "chunk": "id",
    "comment": "id",
    "dataset": "id",
    "dataset_profile": "dataset_id",
    "entity": "id",
    "entity_match": "id",
    "entity_relationship": "id",
    "entity_relationship_candidate": "id",
    "event": "id",
    "face": "id",
    "face_match": "id",
    "file": "id",
    "image": "id",
    "location": "id",
    "mention": "id",
    "mention_relationship": "id",
    "person": "id",
    "search": "id",
    "table_mapping": "id",
    "tag": "id",
    "user": "id",
}

CAPTURE_FUNCTIONS: list[str] = [
    """
CREATE OR REPLACE FUNCTION cipher_capture_deleted() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF to_regclass('pg_temp.cipher_deleted_rows') IS NULL THEN
        CREATE TEMP TABLE cipher_deleted_rows (table_name text NOT NULL, id text NOT NULL) ON COMMIT DELETE ROWS;
    END IF;
    EXECUTE 'INSERT INTO pg_temp.cipher_deleted_rows VALUES ($1, $2)'
        USING TG_TABLE_NAME, to_jsonb(OLD) ->> TG_ARGV[0];
    RETURN NULL;
END
$$
""",
    """
CREATE OR REPLACE FUNCTION cipher_take_deleted_rows() RETURNS TABLE (table_name text, id text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF to_regclass('pg_temp.cipher_deleted_rows') IS NOT NULL THEN
        RETURN QUERY EXECUTE 'DELETE FROM pg_temp.cipher_deleted_rows RETURNING table_name, id';
    END IF;
END
$$
""",
]

TAKE_DELETED_SQL = "SELECT table_name, id FROM cipher_take_deleted_rows()"


def capture_trigger_sql(table: str, key: str) -> list[str]:
    """(Re)create the capture trigger on `table`, recording `key` of each deleted row."""
    return [
        f'DROP TRIGGER IF EXISTS cipher_capture_deleted ON "{table}"',
        f'CREATE TRIGGER cipher_capture_deleted AFTER DELETE ON "{table}" FOR EACH ROW '
        f"WHEN (current_setting('{CAPTURE_SETTING}', true) = 'on') "
        f"EXECUTE FUNCTION cipher_capture_deleted('{key}')",
    ]
