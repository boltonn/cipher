"""Indexes for opening a file (its relationships) and for listing a dataset's files by name.

Both read a whole table per page: 1.2 s and 0.9 s on Enron.

Revision ID: 0143_file_page_indexes
Revises: 0142_leakproof_functions
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0143_file_page_indexes"
down_revision: str | None = "0142_leakproof_functions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.create_index(
        "ix_mention_relationship_file_id",
        "mention_relationship",
        ["file_id"],
        postgresql_where=sa.text("file_id IS NOT NULL"),
    )
    op.create_index("ix_file_dataset_filename", "file", ["dataset_id", sa.text('filename COLLATE "C"')])


def downgrade() -> None:  # noqa: D103
    op.drop_index("ix_file_dataset_filename", table_name="file")
    op.drop_index("ix_mention_relationship_file_id", table_name="mention_relationship")
