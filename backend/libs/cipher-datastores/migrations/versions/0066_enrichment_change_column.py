"""`enrichment` records when each row last changed, like every other table a read model syncs from.

The table-mapping read model shows each file's emit progress (its `table_extraction` row), so status
changes must move a change time: install the `cipher_touch` trigger and index `date_updated`.

Revision ID: 0066_enrichment_change_column
Revises: 0065_relationship_type_cleanup
Create Date: 2026-11-23
"""

from collections.abc import Sequence

from alembic import op

from cipher.datastores.postgres.tables.changes import touch_trigger_sql

revision: str = "0066_enrichment_change_column"
down_revision: str | None = "0065_relationship_type_cleanup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for statement in touch_trigger_sql("enrichment", "date_updated"):
        op.execute(statement)
    op.create_index("ix_enrichment_date_updated", "enrichment", ["date_updated"])


def downgrade() -> None:
    op.drop_index("ix_enrichment_date_updated", table_name="enrichment")
    op.execute('DROP TRIGGER IF EXISTS cipher_touch ON "enrichment"')
