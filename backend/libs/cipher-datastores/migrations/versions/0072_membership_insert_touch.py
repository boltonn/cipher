"""Adding a dataset membership marks the user and dataset changed (memberships have no change column).

Revision ID: 0072_membership_insert_touch
Revises: 0071_dataset_access
Create Date: 2026-11-24
"""

from collections.abc import Sequence

from alembic import op

from cipher.datastores.postgres.tables.changes import PARENT_TOUCHES, parent_touch_sql

revision: str = "0072_membership_insert_touch"
down_revision: str | None = "0071_dataset_access"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    for touch in PARENT_TOUCHES:
        if touch.on_insert:
            for statement in parent_touch_sql(touch):
                op.execute(statement)


def downgrade() -> None:
    for touch in PARENT_TOUCHES:
        if touch.on_insert:
            op.execute(f'DROP TRIGGER IF EXISTS {touch.name}_added ON "{touch.child}"')
