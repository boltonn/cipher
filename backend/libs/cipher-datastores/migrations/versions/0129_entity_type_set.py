"""`entity.is_type_set`: an analyst changed this entity's type, so resolution keeps it.

Revision ID: 0129_entity_type_set
Revises: 0128_touch_moved_parents
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0129_entity_type_set"
down_revision: str | None = "0128_touch_moved_parents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("entity", sa.Column("is_type_set", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:  # noqa: D103
    op.drop_column("entity", "is_type_set")
