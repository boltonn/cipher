"""Summaries of files without text: a summary chunk may hang on the file's bytes (`chunk.sha256`) instead of a text.

A photo or a code file has no extracted text, so its summary chunk is keyed by the sha256 every copy shares;
search groups by `coalesce(text_id, sha256)`. Exactly one of the two is set, and only summaries use bytes.
Re-creates `cipher_content_datasets`, which now also keeps those chunks' datasets and copy fields.
Revision ID: 0115_byte_summaries. Revises: 0114_fixed_device_runs.
"""

import sqlalchemy as sa
from alembic import op

from cipher.datastores.postgres.tables.access import TRIGGER_FUNCTIONS

revision = "0115_byte_summaries"
down_revision = "0114_fixed_device_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add `chunk.sha256`, let `text_id` be empty for it, and refresh the datasets function."""
    op.add_column("chunk", sa.Column("sha256", sa.String(), nullable=True))
    op.alter_column("chunk", "text_id", nullable=True)
    op.create_index("ix_chunk_sha256", "chunk", ["sha256"], postgresql_where=sa.text("sha256 IS NOT NULL"))
    op.create_check_constraint("ck_chunk_text_or_bytes", "chunk", "num_nonnulls(text_id, sha256) = 1")
    op.create_check_constraint("ck_chunk_bytes_only_summary", "chunk", "sha256 IS NULL OR is_summary")
    for statement in TRIGGER_FUNCTIONS:
        op.execute(statement)


def downgrade() -> None:
    """Drop the summaries of files without text (they have no text to hang on) and the column."""
    op.execute("DELETE FROM chunk WHERE sha256 IS NOT NULL")
    op.drop_constraint("ck_chunk_bytes_only_summary", "chunk")
    op.drop_constraint("ck_chunk_text_or_bytes", "chunk")
    op.drop_index("ix_chunk_sha256", "chunk")
    op.alter_column("chunk", "text_id", nullable=False)
    op.drop_column("chunk", "sha256")
