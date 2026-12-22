"""Emblems an analyst separated from a look-alike group stay apart.

`emblem.look_alike_group`: emblems group as look-alikes only with emblems holding the same value (NULL with NULL).
Separating gives the chosen emblems one new value.

Revision ID: 0127_emblem_look_alike_group
Revises: 0126_name_group_touch_lookup
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0127_emblem_look_alike_group"
down_revision: str | None = "0126_name_group_touch_lookup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.add_column("emblem", sa.Column("look_alike_group", sa.String(), nullable=True))


def downgrade() -> None:  # noqa: D103
    op.drop_column("emblem", "look_alike_group")
