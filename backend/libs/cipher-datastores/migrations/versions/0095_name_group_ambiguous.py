"""An ambiguous name group: a name that could be several entities, left unresolved with its suggestions kept.

Revision ID: 0095_name_group_ambiguous
Revises: 0094_person_birth_place
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0095_name_group_ambiguous"
down_revision: str | None = "0094_person_birth_place"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("name_group", sa.Column("is_ambiguous", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column(
        "name_group",
        sa.Column("ambiguity_reviewed_by", sa.String(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("name_group", "ambiguity_reviewed_by")
    op.drop_column("name_group", "is_ambiguous")
