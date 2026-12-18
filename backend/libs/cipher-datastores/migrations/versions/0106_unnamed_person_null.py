"""Unnamed persons have no display name instead of the "Unnamed Person" placeholder.

Revision ID: 0106_unnamed_person_null
Revises: 0105_shared_content
"""

from alembic import op

revision = "0106_unnamed_person_null"
down_revision = "0105_shared_content"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("entity", "display_name", nullable=True)
    op.execute(
        "UPDATE entity SET display_name = NULL, display_name_normalized = '' "
        "WHERE entity_type = 'PERSON' AND display_name = 'Unnamed Person'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE entity SET display_name = 'Unnamed Person', display_name_normalized = 'unnamed person' "
        "WHERE display_name IS NULL"
    )
    op.alter_column("entity", "display_name", nullable=False)
