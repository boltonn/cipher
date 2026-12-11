"""Who confirmed a relationship, and the pending-suggestion index that never matched.

`entity_relationship.reviewed_by` / `date_reviewed`: the analyst who added, edited or accepted the
edge (from the session). The rest of an edge's evidence is derived on read.

`ix_entity_relationship_candidate_pending` was created with `status = 'pending'`, but the
non-native enum stores names ('PENDING'), so the partial index was always empty.

Revision ID: 0075_relationship_reviewer
Revises: 0074_translation
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0075_relationship_reviewer"
down_revision: str | None = "0074_translation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PENDING_INDEX = "ix_entity_relationship_candidate_pending"


def _pending_index(status: str) -> None:
    op.drop_index(_PENDING_INDEX, table_name="entity_relationship_candidate", if_exists=True)
    op.create_index(
        _PENDING_INDEX,
        "entity_relationship_candidate",
        ["dataset_id", "status"],
        postgresql_where=sa.text(f"status = '{status}'"),
    )


def upgrade() -> None:
    """Add the reviewer columns and rebuild the pending index on the stored enum name."""
    op.add_column(
        "entity_relationship",
        sa.Column("reviewed_by", sa.String(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True),
    )
    op.add_column("entity_relationship", sa.Column("date_reviewed", sa.DateTime(timezone=True), nullable=True))
    _pending_index("PENDING")


def downgrade() -> None:
    """Drop the reviewer columns and restore the original index."""
    _pending_index("pending")
    op.drop_column("entity_relationship", "date_reviewed")
    op.drop_column("entity_relationship", "reviewed_by")
