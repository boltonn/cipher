"""entity.event_id: an event an analyst added to the graph is an `event` entity sharing the event's id.

Revision ID: 0091_entity_event_bridge
Revises: 0090_run_log_tail
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0091_entity_event_bridge"
down_revision: str | None = "0090_run_log_tail"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE entity ADD COLUMN event_id varchar REFERENCES event(id) ON DELETE CASCADE")
    op.execute("ALTER TABLE entity ADD CONSTRAINT entity_event_id_key UNIQUE (event_id)")


def downgrade() -> None:
    op.execute("DELETE FROM entity WHERE event_id IS NOT NULL")
    op.execute("ALTER TABLE entity DROP COLUMN event_id")
