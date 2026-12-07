"""Vehicle entities: a `vehicle` detail row per vehicle entity (make, model, year, colour, body type, VIN).

The plate is a `license_plate` selector the vehicle `has_selector`. Row-level security follows the
entity, like every detail table, and a change to the row marks its entity changed.

Revision ID: 0079_vehicle
Revises: 0078_entity_tables
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from cipher.datastores.postgres.tables.access import access_sql
from cipher.datastores.postgres.tables.changes import PARENT_TOUCHES, parent_touch_sql, touch_trigger_sql

revision: str = "0079_vehicle"
down_revision: str | None = "0078_entity_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create `vehicle`, its access policies and change triggers."""
    op.create_table(
        "vehicle",
        sa.Column("entity_id", sa.String(), sa.ForeignKey("entity.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("make", sa.String(), nullable=True),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("color", sa.String(), nullable=True),
        sa.Column("body_type", sa.String(), nullable=True),
        sa.Column("vin", sa.String(17), nullable=True),
        sa.Column("date_created", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("date_updated", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_vehicle_vin", "vehicle", ["vin"])
    for statement in access_sql():
        op.execute(statement)
    for statement in touch_trigger_sql("vehicle", "date_updated"):
        op.execute(statement)
    for touch in PARENT_TOUCHES:
        if touch.child == "vehicle":
            for statement in parent_touch_sql(touch):
                op.execute(statement)


def downgrade() -> None:
    """Drop `vehicle` (vehicle entities stay, without their detail)."""
    op.drop_table("vehicle")
