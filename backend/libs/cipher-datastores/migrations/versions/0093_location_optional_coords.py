"""A location may have no coordinates: a street address read from a document is still a place.

Revision ID: 0093_location_optional_coords
Revises: 0092_chunk_dup_file_ids_index
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0093_location_optional_coords"
down_revision: str | None = "0092_chunk_dup_file_ids_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for column in ("geom", "latitude", "longitude"):
        op.alter_column("location", column, nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM location WHERE geom IS NULL")
    for column in ("geom", "latitude", "longitude"):
        op.alter_column("location", column, nullable=False)
