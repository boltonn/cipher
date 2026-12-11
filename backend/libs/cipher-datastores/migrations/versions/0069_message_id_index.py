"""Index `extracted_text.metadata->>'message_id'`: emails are looked up by message (the read model's emails).

Revision ID: 0069_message_id_index
Revises: 0068_parent_touch_triggers
Create Date: 2026-11-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0069_message_id_index"
down_revision: str | None = "0068_parent_touch_triggers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_extracted_text_message_id ON extracted_text "
        "((metadata->>'message_id')) WHERE metadata ? 'message_id'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_extracted_text_message_id")
