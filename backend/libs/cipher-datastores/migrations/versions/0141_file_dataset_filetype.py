"""An index that counts a dataset's files, bytes and texts per filetype without reading the files.

The time estimates count them on every refresh while steps run; each count read the whole `file` table (0.3 s on Enron).

Revision ID: 0141_file_dataset_filetype
Revises: 0140_plan_filetype_selection
Create Date: 2026-12-28
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0141_file_dataset_filetype"
down_revision: str | None = "0140_plan_filetype_selection"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.create_index(
        "ix_file_dataset_filetype",
        "file",
        ["dataset_id", "filetype_group", "filetype"],
        postgresql_include=["size", "text_id"],
    )


def downgrade() -> None:  # noqa: D103
    op.drop_index("ix_file_dataset_filetype", table_name="file")
