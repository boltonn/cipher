"""`file.folder_path`: the folder a file sits in, so browsing a folder never reads the files below it.

A stored generated column (`path` minus its last part, C-ordered) with a `(dataset_id, folder_path)`
index: a folder's files are one index lookup and its subfolders one index probe each.

Revision ID: 0084_file_folder_path
Revises: 0083_name_group
Create Date: 2026-12-10
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0084_file_folder_path"
down_revision: str | None = "0083_name_group"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the column (rewrites `file`) and its index."""
    op.execute(
        "ALTER TABLE file ADD COLUMN folder_path varchar COLLATE \"C\" "
        "GENERATED ALWAYS AS (regexp_replace(path, '[^/]*$', '')) STORED"
    )
    op.create_index("ix_file_dataset_folder", "file", ["dataset_id", "folder_path"])


def downgrade() -> None:
    """Drop the index and column."""
    op.drop_index("ix_file_dataset_folder", table_name="file")
    op.drop_column("file", "folder_path")
