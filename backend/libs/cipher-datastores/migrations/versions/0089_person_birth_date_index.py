"""Index person.date_of_birth: the person page suggests people with the same date of birth.

Revision ID: 0089_person_birth_date_index
Revises: 0088_tag_definition
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0089_person_birth_date_index"
down_revision: str | None = "0088_tag_definition"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_person_date_of_birth ON person (date_of_birth) WHERE date_of_birth IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_person_date_of_birth")
