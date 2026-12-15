"""tag_definition lists every tag per target type -- built-in, described or only applied -- in one place.

Rows are added the first time anything applies a tag (analyst, model or step); the description stays empty
until someone describes it. Seeds the built-in tags, backfills the rest from `tag`, adds `date_updated`.

Revision ID: 0103_tag_registry
Revises: 0102_tag_definition_icon
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0103_tag_registry"
down_revision: str | None = "0102_tag_definition_icon"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


BUILT_IN = (
    (
        "identity_document",
        "A passport, national ID card, driving licence, visa or residence permit. "
        "Labelling a file queues identity document reading for it.",
        "id-card",
    ),
    ("has_text", "An image with text worth reading by OCR.", "scan-text"),
    (
        "event",
        "Text about an event someone takes part in (a meeting, trip, booking, gathering).",
        "calendar-days",
    ),
)


def upgrade() -> None:
    op.alter_column("tag_definition", "description", existing_type=sa.String(), nullable=True)
    op.add_column(
        "tag_definition",
        sa.Column("date_updated", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    for name, description, icon in BUILT_IN:
        op.execute(
            sa.text(
                "INSERT INTO tag_definition (id, target_type, name, description, icon, date_created, date_updated) "
                "VALUES (gen_random_uuid()::text, 'CONTENT', :name, :description, :icon, now(), now()) "
                "ON CONFLICT DO NOTHING"
            ).bindparams(name=name, description=description, icon=icon)
        )
    op.execute(
        "INSERT INTO tag_definition (id, target_type, name, date_created) "
        "SELECT gen_random_uuid()::text, target_type, tag, now() FROM (SELECT DISTINCT target_type, tag FROM tag) t "
        "ON CONFLICT DO NOTHING"
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM tag_definition WHERE description IS NULL OR name IN ('identity_document', 'has_text', 'event')"
    )
    op.drop_column("tag_definition", "date_updated")
    op.alter_column("tag_definition", "description", existing_type=sa.String(), nullable=False)
