"""A deleted (or re-chunked) mention marks its chunk changed, so the chunk read model drops the entity.

Revision ID: 0070_chunk_parent_touch
Revises: 0069_message_id_index
Create Date: 2026-11-23
"""

from collections.abc import Sequence

from alembic import op

from cipher.datastores.postgres.tables.changes import PARENT_TOUCHES, parent_touch_sql

revision: str = "0070_chunk_parent_touch"
down_revision: str | None = "0069_message_id_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TOUCH = next(t for t in PARENT_TOUCHES if t.child == "mention" and t.parent == "chunk")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    for statement in parent_touch_sql(_TOUCH):
        op.execute(statement)


def downgrade() -> None:
    op.execute(f'DROP TRIGGER IF EXISTS {_TOUCH.name} ON "mention"')
    op.execute(f'DROP TRIGGER IF EXISTS {_TOUCH.name}_moved ON "mention"')
