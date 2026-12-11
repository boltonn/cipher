"""`extracted_text.layout`: text blocks with their boxes on OCR'd pages.

Indra OCR reports each block and line it read with its place on the page. Kept so a page can be
shown with its text regions, a translation drawn in place, and an analyst can fix a block's text or box.

Revision ID: 0081_extracted_text_layout
Revises: 0080_entity_display_name_set
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0081_extracted_text_layout"
down_revision: str | None = "0080_entity_display_name_set"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the column (empty until pages are OCR'd with an engine that reports positions)."""
    op.add_column("extracted_text", sa.Column("layout", JSONB(), nullable=True))


def downgrade() -> None:
    """Drop the column."""
    op.drop_column("extracted_text", "layout")
