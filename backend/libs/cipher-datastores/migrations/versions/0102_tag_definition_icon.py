"""Described tags can carry an icon shown with the tag.

Revision ID: 0102_tag_definition_icon
Revises: 0101_location_parts_selector
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0102_tag_definition_icon"
down_revision: str | None = "0101_location_parts_selector"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tag_definition", sa.Column("icon", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("tag_definition", "icon")
