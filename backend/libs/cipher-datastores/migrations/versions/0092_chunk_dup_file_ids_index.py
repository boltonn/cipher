"""Index chunk.duplicate_file_ids: per-file chunk lookups (`file_id = :f OR duplicate_file_ids @> :f`)
were a full scan of chunk once a dataset had a million chunks.

Revision ID: 0092_chunk_dup_file_ids_index
Revises: 0091_entity_event_bridge
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0092_chunk_dup_file_ids_index"
down_revision: str | None = "0091_entity_event_bridge"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_chunk_duplicate_file_ids "
            "ON chunk USING gin (duplicate_file_ids jsonb_path_ops)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_chunk_duplicate_file_ids")
