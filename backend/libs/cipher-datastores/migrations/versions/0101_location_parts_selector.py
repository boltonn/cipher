"""Locations can be parts of another (a route's waypoints) and name the selector observed there.

Revision ID: 0101_location_parts_selector
Revises: 0100_address_names
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0101_location_parts_selector"
down_revision: str | None = "0100_address_names"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "location",
        sa.Column("parent_id", sa.String(), sa.ForeignKey("location.id", ondelete="CASCADE"), nullable=True),
    )
    op.add_column("location", sa.Column("sequence", sa.Integer(), nullable=True))
    op.add_column("location", sa.Column("selector_type", sa.String(length=32), nullable=True))
    op.add_column("location", sa.Column("selector_value", sa.String(), nullable=True))
    op.create_index("ix_location_parent_id", "location", ["parent_id"])
    op.create_index(
        "ix_location_selector",
        "location",
        ["selector_type", "selector_value", "date_recorded"],
        postgresql_where=sa.text("selector_value IS NOT NULL"),
    )
    op.drop_index("uq_location_file_source", table_name="location")
    op.create_index(
        "uq_location_file_source",
        "location",
        ["file_id", "source"],
        unique=True,
        postgresql_where=sa.text("source <> 'COORDINATE_MENTION' AND parent_id IS NULL"),
    )


def downgrade() -> None:
    op.execute("DELETE FROM location WHERE parent_id IS NOT NULL")
    op.drop_index("uq_location_file_source", table_name="location")
    op.create_index(
        "uq_location_file_source",
        "location",
        ["file_id", "source"],
        unique=True,
        postgresql_where=sa.text("source <> 'COORDINATE_MENTION'"),
    )
    op.drop_index("ix_location_selector", table_name="location")
    op.drop_index("ix_location_parent_id", table_name="location")
    for column in ("selector_value", "selector_type", "sequence", "parent_id"):
        op.drop_column("location", column)
