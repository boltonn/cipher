"""When an analyst checked every mention in a text: `extracted_text.date_mentions_checked`.

`is_mentions_corrected` flips on the first fix, so it can't say a text is fully reviewed; this date is set only by
"Mark mentions checked" in the text view (cleared by undoing it), and picks out gold and retraining texts.

Revision ID: 0123_text_mentions_checked
Revises: 0122_emblem
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0123_text_mentions_checked"
down_revision: str | None = "0122_emblem"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the column (empty: no text is checked yet)."""
    op.add_column("extracted_text", sa.Column("date_mentions_checked", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Drop the column."""
    op.drop_column("extracted_text", "date_mentions_checked")
