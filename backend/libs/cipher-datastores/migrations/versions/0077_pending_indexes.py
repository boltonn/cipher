"""Rebuild the face-match and entity-match pending indexes on the stored enum name.

Both were created with `status = 'pending'`, but the non-native enum stores names ('PENDING'), so
the partial indexes matched nothing (same bug as 0075 fixed for relationship candidates).

Revision ID: 0077_pending_indexes
Revises: 0076_translation_review
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0077_pending_indexes"
down_revision: str | None = "0076_translation_review"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEXES = (
    ("idx_face_match_pending", "face_match", ["person_id", "status"]),
    ("ix_entity_match_pending", "entity_match", ["dataset_id", "status"]),
)


def _rebuild(status: str) -> None:
    for name, table, columns in _INDEXES:
        op.drop_index(name, table_name=table, if_exists=True)
        op.create_index(name, table, columns, postgresql_where=sa.text(f"status = '{status}'"))


def upgrade() -> None:
    """Match the stored enum name."""
    _rebuild("PENDING")


def downgrade() -> None:
    """Restore the original (never-matching) predicate."""
    _rebuild("pending")
