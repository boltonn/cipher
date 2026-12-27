"""`enrichment_run.filetype_selection`: the files a whole plan was limited to.

Offered again when more analytics are chosen for the dataset. Null: every file.

Revision ID: 0132_plan_filetype_selection
Revises: 0131_identity_document_candidate
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0132_plan_filetype_selection"
down_revision: str | None = "0131_identity_document_candidate"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.add_column("enrichment_run", sa.Column("filetype_selection", postgresql.JSONB(), nullable=True))


def downgrade() -> None:  # noqa: D103
    op.drop_column("enrichment_run", "filetype_selection")
