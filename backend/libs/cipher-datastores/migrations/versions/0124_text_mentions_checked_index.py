"""Index the texts an analyst checked: partial index on `extracted_text.date_mentions_checked`.

Search's "Mentions checked" filter lists the checked texts on every query; without this it scans every text.

Revision ID: 0124_text_mentions_checked_index
Revises: 0123_text_mentions_checked
Create Date: 2026-12-20
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0124_text_mentions_checked_index"
down_revision: str | None = "0123_text_mentions_checked"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Index only checked texts (a few hundred), so the index stays tiny."""
    op.create_index(
        "ix_extracted_text_mentions_checked",
        "extracted_text",
        ["date_mentions_checked"],
        postgresql_where="date_mentions_checked IS NOT NULL",
    )


def downgrade() -> None:
    """Drop the index."""
    op.drop_index("ix_extracted_text_mentions_checked", table_name="extracted_text")
