"""Translation review: the source text of each translation and the datasets it was translated for.

Revision ID: 0076_translation_review
Revises: 0075_relationship_reviewer
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision: str = "0076_translation_review"
down_revision: str | None = "0075_relationship_reviewer"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add `text_source` and `dataset_ids` (filled as translations are next used)."""
    op.add_column("translation", sa.Column("text_source", sa.Text(), nullable=True))
    op.add_column(
        "translation",
        sa.Column("dataset_ids", ARRAY(sa.String()), nullable=False, server_default=sa.text("'{}'::varchar[]")),
    )
    op.create_index("ix_translation_dataset_ids", "translation", ["dataset_ids"], postgresql_using="gin")


def downgrade() -> None:
    """Drop the review columns."""
    op.drop_index("ix_translation_dataset_ids", table_name="translation")
    op.drop_column("translation", "dataset_ids")
    op.drop_column("translation", "text_source")
