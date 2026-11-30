"""Knowledge belongs to datasets: `dataset_ids` on entities, relationships and events, decks, row-level security.

Backfill: a row belongs to the dataset it was found in plus every dataset with a mention resolved
to it; face clusters to their photos' datasets; gazetteer places to an open "Places gazetteer" deck;
analyst-made entities with no dataset to an "Unsorted knowledge" deck. Anything still in no dataset
afterwards is deleted unless verified. See docs/access-control.md.

Revision ID: 0071_dataset_access
Revises: 0070_chunk_parent_touch
Create Date: 2026-11-23
"""

from collections.abc import Sequence
from uuid import uuid4

from alembic import op

from cipher.datastores.postgres.tables.access import access_sql

revision: str = "0071_dataset_access"
down_revision: str | None = "0070_chunk_parent_touch"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("entity", "entity_relationship", "event")


def _deck(name: str, *, is_open: bool) -> str:
    deck_id = str(uuid4())
    op.execute(
        "INSERT INTO dataset (id, name, description, kind, is_open, is_discoverable, date_created, date_last_updated) "
        f"VALUES ('{deck_id}', '{name}', NULL, 'DECK', {str(is_open).lower()}, false, now(), now()) "
        "ON CONFLICT (name) DO NOTHING"
    )
    return f"(SELECT id FROM dataset WHERE name = '{name}')"


def upgrade() -> None:  # noqa: D103
    op.execute("ALTER TABLE dataset ADD COLUMN IF NOT EXISTS kind varchar(5) NOT NULL DEFAULT 'FILES'")
    op.execute("ALTER TABLE dataset ADD COLUMN IF NOT EXISTS is_open boolean NOT NULL DEFAULT false")
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS dataset_ids text[] NOT NULL DEFAULT '{{}}'")
        op.execute(f"UPDATE {table} SET dataset_ids = ARRAY[dataset_id::text] WHERE dataset_id IS NOT NULL")

    op.execute(
        "UPDATE entity e SET dataset_ids = ARRAY(SELECT DISTINCT unnest(e.dataset_ids || m.ids)) "
        "FROM (SELECT entity_id, array_agg(DISTINCT dataset_id::text) AS ids FROM mention "
        "WHERE entity_id IS NOT NULL GROUP BY entity_id) m "
        "WHERE e.id = m.entity_id AND NOT e.dataset_ids @> m.ids"
    )
    op.execute(
        "UPDATE entity e SET dataset_ids = ARRAY(SELECT DISTINCT unnest(e.dataset_ids || f.ids)) "
        "FROM (SELECT fa.person_id, array_agg(DISTINCT fi.dataset_id::text) AS ids FROM face fa "
        "JOIN file fi ON fi.sha256 = fa.image_id WHERE fa.person_id IS NOT NULL GROUP BY fa.person_id) f "
        "WHERE e.person_id = f.person_id AND NOT e.dataset_ids @> f.ids"
    )
    gazetteer = _deck("Places gazetteer", is_open=True)
    op.execute(
        f"UPDATE entity SET dataset_ids = dataset_ids || {gazetteer}::text "
        "WHERE entity_type = 'LOCATION' AND source = 'IMPORT'"
    )
    unsorted = _deck("Unsorted knowledge", is_open=False)
    op.execute(
        f"UPDATE entity SET dataset_ids = ARRAY[{unsorted}::text] "
        "WHERE cardinality(dataset_ids) = 0 AND (source = 'MANUAL' OR is_verified)"
    )
    op.execute(
        "UPDATE entity_relationship r SET dataset_ids = "
        "ARRAY(SELECT unnest(s.dataset_ids) INTERSECT SELECT unnest(t.dataset_ids)) "
        "FROM entity s, entity t WHERE r.dataset_id IS NULL AND s.id = r.src_entity_id AND t.id = r.dst_entity_id"
    )
    op.execute("DELETE FROM entity WHERE cardinality(dataset_ids) = 0")

    op.execute("CREATE INDEX IF NOT EXISTS ix_entity_dataset_ids ON entity USING gin (dataset_ids)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_entity_relationship_dataset_ids ON entity_relationship USING gin (dataset_ids)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_event_dataset_ids ON event USING gin (dataset_ids)")
    for statement in access_sql():
        op.execute(statement)


def downgrade() -> None:  # noqa: D103
    from cipher.datastores.postgres.tables.access import TRIGGER_SQL, VISIBILITY

    for table, name in TRIGGER_SQL:
        op.execute(f'DROP TRIGGER IF EXISTS {name} ON "{table}"')
    for table in VISIBILITY:
        for name in ("cipher_read", "cipher_insert", "cipher_update", "cipher_delete"):
            op.execute(f'DROP POLICY IF EXISTS {name} ON "{table}"')
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS dataset_ids")
    op.execute("DELETE FROM dataset WHERE kind = 'DECK'")
    op.execute("ALTER TABLE dataset DROP COLUMN IF EXISTS is_open")
    op.execute("ALTER TABLE dataset DROP COLUMN IF EXISTS kind")
