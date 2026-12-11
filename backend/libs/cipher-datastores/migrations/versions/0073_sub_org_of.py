"""Rename relationship type `part_of` to `sub_org_of` (a sub-organization under its parent).

Non-native enum columns store the member NAME, so stored rows go from 'PART_OF' to 'SUB_ORG_OF'.

Revision ID: 0073_sub_org_of
Revises: 0072_membership_insert_touch
Create Date: 2026-11-29
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0073_sub_org_of"
down_revision: str | None = "0072_membership_insert_touch"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("entity_relationship", "entity_relationship_candidate", "mention_relationship")


def upgrade() -> None:
    """Rewrite stored PART_OF to SUB_ORG_OF."""
    for table in _TABLES:
        op.execute(f"UPDATE {table} SET relationship_type = 'SUB_ORG_OF' WHERE relationship_type = 'PART_OF'")


def downgrade() -> None:
    """Back to PART_OF."""
    for table in _TABLES:
        op.execute(f"UPDATE {table} SET relationship_type = 'PART_OF' WHERE relationship_type = 'SUB_ORG_OF'")
