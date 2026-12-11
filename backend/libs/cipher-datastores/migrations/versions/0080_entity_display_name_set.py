"""`entity.is_display_name_set`: an analyst set this name, so automatic re-picking leaves it alone.

Resolution re-picks an entity's display name from its spellings (`cipher.names.pick_display_name`)
as mentions and merges change; a name typed by hand, a verified entity or a linked person keeps its own.

Revision ID: 0080_entity_display_name_set
Revises: 0079_vehicle
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0080_entity_display_name_set"
down_revision: str | None = "0079_vehicle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the flag (false for every existing entity)."""
    op.add_column("entity", sa.Column("is_display_name_set", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    """Drop the flag."""
    op.drop_column("entity", "is_display_name_set")
