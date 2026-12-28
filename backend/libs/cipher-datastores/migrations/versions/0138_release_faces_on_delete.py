"""Deleting a person or organization unassigns its faces and emblems.

It failed when one of them was a representative: the foreign key clears only the owner, and a representative must
have one. The `cipher_unassign` trigger clears the rest, whichever step deletes the owner. Also sets the defaults that
databases built by `create_tables` lacked: without them no emblem could be saved.

Revision ID: 0138_release_faces_on_delete
Revises: 0136_run_computer_startup_text
Create Date: 2026-12-25
"""

from collections.abc import Sequence

from alembic import op

from cipher.datastores.postgres.tables.access import TRIGGER_FUNCTIONS, TRIGGER_SQL

revision: str = "0138_release_faces_on_delete"
down_revision: str | None = "0136_run_computer_startup_text"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    for statement in TRIGGER_FUNCTIONS:
        if "cipher_unassign()" in statement:
            op.execute(statement)
    for table in ("face", "emblem"):
        for statement in TRIGGER_SQL[(table, "cipher_unassign")]:
            op.execute(statement)
    op.execute("ALTER TABLE emblem ALTER COLUMN is_representative SET DEFAULT false")
    op.execute("ALTER TABLE emblem ALTER COLUMN is_primary SET DEFAULT false")
    op.execute(
        "ALTER TABLE identity_document ALTER COLUMN page_number SET DEFAULT 1, ALTER COLUMN is_name_truncated SET DEFAULT false, "
        "ALTER COLUMN is_specimen SET DEFAULT false, ALTER COLUMN is_corrected SET DEFAULT false, "
        "ALTER COLUMN date_created SET DEFAULT now(), ALTER COLUMN date_updated SET DEFAULT now()"
    )


def downgrade() -> None:
    """Keeps the trigger and defaults: without them the deletes and inserts fail."""
