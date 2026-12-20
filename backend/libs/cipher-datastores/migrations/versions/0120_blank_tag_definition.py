"""Seed the built-in `blank` tag's description and icon, also when tagging images already added its bare row.

Revision ID: 0120_blank_tag_definition
Revises: 0119_drop_found_in_dataset
"""

import sqlalchemy as sa
from alembic import op

revision = "0120_blank_tag_definition"
down_revision = "0119_drop_found_in_dataset"
branch_labels = None
depends_on = None

_DESCRIPTION = (
    "An image that is one flat colour or fully transparent. Left out of image search unless filtered for, and "
    "skipped by image embedding, face detection and OCR. Set by a pixel check."
)


def upgrade() -> None:  # noqa: D103
    op.execute(
        sa.text(
            "INSERT INTO tag_definition (id, target_type, name, description, icon) "
            "VALUES (gen_random_uuid()::text, 'CONTENT', 'blank', :description, 'square-dashed') "
            "ON CONFLICT (target_type, lower(name::text)) DO UPDATE "
            "SET description = excluded.description, icon = excluded.icon, date_updated = now()"
        ).bindparams(description=_DESCRIPTION)
    )


def downgrade() -> None:  # noqa: D103
    op.execute(
        "UPDATE tag_definition SET description = NULL, icon = NULL WHERE target_type = 'CONTENT' AND name = 'blank'"
    )
