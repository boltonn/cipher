"""An update marks a child's old parent changed only when the child really moved to another parent.

The `_moved` parent-touch triggers fired on every update of the child table: resolution setting a mention's
`entity_id` rewrote the mention's chunk row (`date_updated` is indexed, so every chunk index, the vector and
full-text ones included), about 20 ms a chunk and most of Enron's 3 h 44 min same-name step. They now compare
the old and new rows and touch only parents whose key column changed.

Revision ID: 0128_touch_moved_parents
Revises: 0127_emblem_look_alike_group
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

from cipher.datastores.postgres.tables.changes import PARENT_TOUCHES, TOUCH_MOVED_PARENTS_FUNCTION, parent_touch_sql

revision: str = "0128_touch_moved_parents"
down_revision: str | None = "0127_emblem_look_alike_group"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.execute(TOUCH_MOVED_PARENTS_FUNCTION)
    for touch in PARENT_TOUCHES:
        if touch.on_update:
            for statement in parent_touch_sql(touch):
                if f"{touch.name}_moved" in statement:
                    op.execute(statement)


def downgrade() -> None:
    """Keeps the narrower triggers: they mark every parent a real move changes."""
