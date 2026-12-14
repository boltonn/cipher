"""A person's place of birth and nationalities, set by an analyst or filled when the documents agree.

Revision ID: 0094_person_birth_place
Revises: 0093_location_optional_coords
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0094_person_birth_place"
down_revision: str | None = "0093_location_optional_coords"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("person", sa.Column("place_of_birth", sa.String(), nullable=True))
    op.add_column(
        "person", sa.Column("nationalities", sa.ARRAY(sa.String()), nullable=False, server_default=sa.text("'{}'"))
    )


def downgrade() -> None:
    op.drop_column("person", "nationalities")
    op.drop_column("person", "place_of_birth")
