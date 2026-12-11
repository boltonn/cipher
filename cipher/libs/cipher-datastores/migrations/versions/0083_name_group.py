"""`name_group`: the Resolve queue counted ahead of time, so it pages in milliseconds at any size.

One row per unresolved name in a dataset with its counts, most common spelling and a snippet (also
with promotions / updates / social / forums mail hidden). Statement triggers on `mention` mark touched
names stale; `refresh_name_groups` recounts them (each resolution run, and a request for the few an
analyst just changed). The upgrade counts every existing name once.

Revision ID: 0083_name_group
Revises: 0082_chunk_text_translated
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from cipher.datastores.postgres.tables.changes import NAME_GROUP_STALE_FUNCTIONS, NAME_GROUP_STALE_TRIGGERS

revision: str = "0083_name_group"
down_revision: str | None = "0082_chunk_text_translated"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the table and triggers, mark every existing name stale; `cipher rekey --name-groups` counts them."""
    op.create_table(
        "name_group",
        sa.Column("dataset_id", sa.String(), sa.ForeignKey("dataset.id", ondelete="CASCADE"), nullable=False),
        sa.Column("normalized_value", sa.String(), nullable=False),
        sa.Column("surface", sa.String(), nullable=True),
        sa.Column("mention_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("file_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_correspondent", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("sample_context", sa.Text(), nullable=True),
        sa.Column("sample_surface", sa.String(), nullable=True),
        sa.Column("visible_surface", sa.String(), nullable=True),
        sa.Column("visible_mention_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("visible_file_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("visible_is_correspondent", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("visible_sample_context", sa.Text(), nullable=True),
        sa.Column("visible_sample_surface", sa.String(), nullable=True),
        sa.Column("is_stale", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("date_computed", sa.DateTime(timezone=True), nullable=True),
        sa.Column("date_marked", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("dataset_id", "normalized_value", name="pk_name_group"),
    )
    op.create_index("ix_name_group_stale", "name_group", ["dataset_id"], postgresql_where=sa.text("is_stale"))
    op.create_index(
        "ix_name_group_rank",
        "name_group",
        ["dataset_id", sa.text("is_correspondent DESC"), sa.text("file_count DESC"), sa.text("mention_count DESC")],
        postgresql_where=sa.text("mention_count > 0"),
    )
    op.create_index(
        "ix_name_group_visible_rank",
        "name_group",
        [
            "dataset_id",
            sa.text("visible_is_correspondent DESC"),
            sa.text("visible_file_count DESC"),
            sa.text("visible_mention_count DESC"),
        ],
        postgresql_where=sa.text("visible_mention_count > 0"),
    )
    op.execute("SET LOCAL lock_timeout = '15s'")
    for statement in [*NAME_GROUP_STALE_FUNCTIONS, *NAME_GROUP_STALE_TRIGGERS]:
        op.execute(statement)
    op.execute(
        "INSERT INTO name_group (dataset_id, normalized_value) "
        "SELECT DISTINCT dataset_id, normalized_value FROM mention "
        "WHERE entity_id IS NULL AND entity_attribute = 'name' AND normalized_value IS NOT NULL AND dataset_id IS NOT NULL"
    )


def downgrade() -> None:
    """Drop the triggers, functions and table."""
    for trigger in ("insert", "update", "delete"):
        op.execute(f"DROP TRIGGER IF EXISTS cipher_name_group_{trigger} ON mention")
    op.execute("DROP FUNCTION IF EXISTS cipher_name_group_stale()")
    op.execute("DROP FUNCTION IF EXISTS cipher_name_group_mark(jsonb)")
    op.drop_table("name_group")
