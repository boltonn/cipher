"""Deleting (or moving) a child row marks its parent row changed, so read models re-project the parent.

An entity's evidence, an event's participants, a person's face count and similar read-model documents
are built from child rows; a deleted child leaves no change time behind. Statement-level triggers mark
the parents (`postgres/tables/changes.py:PARENT_TOUCHES`), and a deleted unresolved mention marks one
remaining mention of its name group. Covers API writes, pipelines and `ON DELETE CASCADE` alike.

Revision ID: 0068_parent_touch_triggers
Revises: 0067_quantized_vector_indexes
Create Date: 2026-11-23
"""

from collections.abc import Sequence

from alembic import op

from cipher.datastores.postgres.tables.changes import (
    NAME_GROUP_TOUCH_SQL,
    PARENT_TOUCHES,
    TOUCH_NAME_GROUP_FUNCTION,
    TOUCH_PARENTS_FUNCTION,
    parent_touch_sql,
)

revision: str = "0068_parent_touch_triggers"
down_revision: str | None = "0067_quantized_vector_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")  # never queue behind a running pipeline for long
    op.execute(TOUCH_PARENTS_FUNCTION)
    op.execute(TOUCH_NAME_GROUP_FUNCTION)
    for touch in PARENT_TOUCHES:
        for statement in parent_touch_sql(touch):
            op.execute(statement)
    for statement in NAME_GROUP_TOUCH_SQL:
        op.execute(statement)


def downgrade() -> None:
    op.execute('DROP TRIGGER IF EXISTS cipher_touch_name_group ON "mention"')
    for touch in PARENT_TOUCHES:
        op.execute(f'DROP TRIGGER IF EXISTS {touch.name} ON "{touch.child}"')
        op.execute(f'DROP TRIGGER IF EXISTS {touch.name}_moved ON "{touch.child}"')
    op.execute("DROP FUNCTION IF EXISTS cipher_touch_name_group()")
    op.execute("DROP FUNCTION IF EXISTS cipher_touch_parents()")
