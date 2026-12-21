"""Seed the built-in `travel` tag (travel-only event pass), also when scoring files already added its bare row.

Revision ID: 0121_travel_tag_definition
Revises: 0120_blank_tag_definition
"""

import sqlalchemy as sa
from alembic import op

revision = "0121_travel_tag_definition"
down_revision = "0120_blank_tag_definition"
branch_labels = None
depends_on = None

_DESCRIPTION = (
    "Text about a trip or stay someone takes part in (a flight, train, car rental, hotel, itinerary). "
    "Set by a travel-only event pass."
)


def upgrade() -> None:  # noqa: D103
    op.execute(
        sa.text(
            "INSERT INTO tag_definition (id, target_type, name, description, icon) "
            "VALUES (gen_random_uuid()::text, 'CONTENT', 'travel', :description, 'plane') "
            "ON CONFLICT (target_type, lower(name::text)) DO UPDATE "
            "SET description = excluded.description, icon = excluded.icon, date_updated = now()"
        ).bindparams(description=_DESCRIPTION)
    )


def downgrade() -> None:  # noqa: D103
    op.execute(
        "UPDATE tag_definition SET description = NULL, icon = NULL WHERE target_type = 'CONTENT' AND name = 'travel'"
    )
