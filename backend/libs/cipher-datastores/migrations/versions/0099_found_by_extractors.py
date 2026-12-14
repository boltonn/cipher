"""`extractors` on `name_group` and `entity_evidence`: which extractors found the row's mentions (email headers,
email signatures, NER...), so the review lists filter by where a name was found without reading mentions.

The upgrade marks every row stale; `cipher rekey --name-groups` (or the next resolution run) fills them.

Revision ID: 0099_found_by_extractors
Revises: 0098_entity_evidence
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

from cipher.datastores.postgres.tables.changes import ENTITY_EVIDENCE_STALE_FUNCTIONS

revision: str = "0099_found_by_extractors"
down_revision: str | None = "0098_entity_evidence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the column and a GIN index to both tables, mark their rows stale, re-mark on an extractor change."""
    for statement in ENTITY_EVIDENCE_STALE_FUNCTIONS:
        op.execute(statement)
    for table in ("name_group", "entity_evidence"):
        op.add_column(
            table, sa.Column("extractors", ARRAY(sa.String()), nullable=False, server_default=sa.text("'{}'"))
        )
        op.create_index(f"ix_{table}_extractors", table, ["extractors"], postgresql_using="gin")
        op.execute(f"UPDATE {table} SET is_stale = true, date_marked = clock_timestamp()")


def downgrade() -> None:
    """Drop the index and column."""
    for table in ("name_group", "entity_evidence"):
        op.drop_index(f"ix_{table}_extractors", table_name=table)
        op.drop_column(table, "extractors")
