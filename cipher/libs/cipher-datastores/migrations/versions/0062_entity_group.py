"""`entity_group`: detail table for the new `group` entity type (mailing lists, chat groups, channels, analyst sets).

`entity.entity_type` is a non-native enum (plain VARCHAR), so `GROUP` needs no type change.
See docs/graph-analytics.md §7.

Revision ID: 0062_entity_group
Revises: 0061_change_columns
Create Date: 2026-11-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from cipher.datastores.postgres.tables.changes import touch_trigger_sql

revision: str = "0062_entity_group"
down_revision: str | None = "0061_change_columns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "entity_group",
        sa.Column("entity_id", sa.String(), sa.ForeignKey("entity.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("dataset_id", sa.String(), sa.ForeignKey("dataset.id", ondelete="CASCADE"), nullable=True),
        sa.Column("kind", sa.String(length=17), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("platform", sa.String(), nullable=True),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("date_created", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("date_updated", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("dataset_id", "kind", "key", name="uq_entity_group_dataset_kind_key"),
    )
    op.create_index("ix_entity_group_dataset_id", "entity_group", ["dataset_id"])
    op.create_index("ix_entity_group_kind", "entity_group", ["kind"])
    for statement in touch_trigger_sql("entity_group", "date_updated"):
        op.execute(statement)


def downgrade() -> None:
    op.drop_table("entity_group")
