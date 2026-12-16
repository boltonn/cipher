"""Group kinds collapse to one per model: email_group, chat_group, club, analyst_set.

Mailing lists, distribution lists, shared mailboxes and email aliases become `email_group`; broadcast
channels become `chat_group` (the platform says which app). The `kind` column stores enum names.

Revision ID: 0104_group_kinds
Revises: 0103_tag_registry
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0104_group_kinds"
down_revision: str | None = "0103_tag_registry"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Fold the email kinds into email_group and broadcast channels into chat_group."""
    op.execute(
        "UPDATE entity_group SET kind = 'EMAIL_GROUP' "
        "WHERE kind IN ('EMAIL_ALIAS', 'MAILING_LIST', 'DISTRIBUTION_LIST', 'SHARED_MAILBOX')"
    )
    op.execute("UPDATE entity_group SET kind = 'CHAT_GROUP' WHERE kind = 'BROADCAST_CHANNEL'")


def downgrade() -> None:
    """Email groups named like `dl-…` go back to distribution lists, the rest to mailing lists."""
    op.execute(
        "UPDATE entity_group SET kind = CASE WHEN key ~* '^dl[-_]' THEN 'DISTRIBUTION_LIST' ELSE 'MAILING_LIST' END "
        "WHERE kind = 'EMAIL_GROUP'"
    )
