"""Translation cache: one row per segment text and target language, plus analyst corrections.

Revision ID: 0074_translation
Revises: 0073_sub_org_of
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0074_translation"
down_revision: str | None = "0073_sub_org_of"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create `translation`."""
    op.create_table(
        "translation",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("source_language", sa.String(8), nullable=True),
        sa.Column("target_language", sa.String(8), nullable=False),
        sa.Column("text_translated", sa.Text(), nullable=False),
        sa.Column("text_machine", sa.Text(), nullable=True),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("issues", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("is_corrected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("corrected_by", sa.String(), nullable=True),
        sa.Column("date_created", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("date_corrected", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Drop `translation`."""
    op.drop_table("translation")
