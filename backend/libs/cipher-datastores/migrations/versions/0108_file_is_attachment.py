"""Mark email attachments on their file rows (`file.is_attachment`), apart from images a body shows inline.

Existing emails are marked by `scripts/backfill_is_attachment.py`.

Revision ID: 0108_file_is_attachment
Revises: 0107_change_times
"""

import sqlalchemy as sa
from alembic import op

revision = "0108_file_is_attachment"
down_revision = "0107_change_times"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("file", sa.Column("is_attachment", sa.Boolean(), nullable=False, server_default="false"))
    op.create_index("ix_file_attachment_parent", "file", ["parent_id"], postgresql_where=sa.text("is_attachment"))


def downgrade() -> None:
    op.drop_index("ix_file_attachment_parent", table_name="file")
    op.drop_column("file", "is_attachment")
