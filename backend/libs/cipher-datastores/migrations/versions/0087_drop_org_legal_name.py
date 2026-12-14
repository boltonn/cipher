"""Drop organization.legal_name: the entity's display name and alias mentions already hold its names.

Revision ID: 0087_drop_org_legal_name
Revises: 0086_person_birth_date
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0087_drop_org_legal_name"
down_revision: str | None = "0086_person_birth_date"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE organization DROP COLUMN IF EXISTS legal_name")


def downgrade() -> None:
    op.execute("ALTER TABLE organization ADD COLUMN legal_name varchar")
