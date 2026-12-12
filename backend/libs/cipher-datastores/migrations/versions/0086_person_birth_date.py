"""person.date_of_birth is a calendar date, not a timestamp.

A timestamp let a birthday entered at local midnight (`1992-02-13 05:00 UTC`) disagree with the same
date read from a document (`1992-02-13 00:00 UTC`), so merges of one person raised a conflict.
Existing values keep their UTC calendar date.

Revision ID: 0086_person_birth_date
Revises: 0085_identity_document
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0086_person_birth_date"
down_revision: str | None = "0085_identity_document"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE person ALTER COLUMN date_of_birth TYPE date USING (date_of_birth AT TIME ZONE 'UTC')::date")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE person ALTER COLUMN date_of_birth TYPE timestamptz USING date_of_birth::timestamp AT TIME ZONE 'UTC'"
    )
