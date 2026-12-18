"""Index `file.filetype`: a search Type filter on single filetypes looks up their groups.

Revision ID: 0109_file_filetype_index
Revises: 0108_file_is_attachment
"""

from alembic import op

revision = "0109_file_filetype_index"
down_revision = "0108_file_is_attachment"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_file_filetype", "file", ["filetype"])


def downgrade() -> None:
    op.drop_index("ix_file_filetype", table_name="file")
