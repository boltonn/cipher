"""Every table a read model syncs from records when each row last changed, via one trigger.

Adds `date_updated` where it was missing, indexes it on the large tables, and installs the
`cipher_touch` trigger on every table in `CHANGE_COLUMNS`, so ORM writes, Core updates, raw SQL and
upserts all move the change time (docs/elasticsearch-read-model.md §6).

Revision ID: 0061_change_columns
Revises: 0060_drop_entity_name_embedding
Create Date: 2026-11-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from cipher.datastores.postgres.tables.changes import CHANGE_COLUMNS, TOUCH_FUNCTION, touch_trigger_sql

revision: str = "0061_change_columns"
down_revision: str | None = "0060_drop_entity_name_embedding"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_COLUMN = (
    "chunk",
    "dataset",
    "entity_match",
    "entity_relationship_candidate",
    "event_participant",
    "event_place",
    "face",
    "face_match",
    "file",
    "image",
    "mention_relationship",
    "search",
)
_INDEXED = ("chunk", "entity", "file", "mention", "tag")


def upgrade() -> None:
    """Add the missing columns and indexes, then the trigger function and triggers."""
    for table in _NEW_COLUMN:
        op.add_column(
            table, sa.Column("date_updated", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())
        )
    for table in _INDEXED:
        op.create_index(f"ix_{table}_date_updated", table, ["date_updated"])
    op.execute(TOUCH_FUNCTION)
    for table, column in CHANGE_COLUMNS.items():
        for statement in touch_trigger_sql(table, column):
            op.execute(statement)


def downgrade() -> None:
    """Drop the triggers, function, indexes and added columns."""
    for table in CHANGE_COLUMNS:
        op.execute(f'DROP TRIGGER IF EXISTS cipher_touch ON "{table}"')
    op.execute("DROP FUNCTION IF EXISTS cipher_touch()")
    for table in _INDEXED:
        op.drop_index(f"ix_{table}_date_updated", table_name=table)
    for table in _NEW_COLUMN:
        op.drop_column(table, "date_updated")
