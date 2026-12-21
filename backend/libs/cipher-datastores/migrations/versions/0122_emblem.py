"""Emblems: logos, crests, seals, patches and flags in images, assigned to organizations and club groups.

Revision ID: 0122_emblem
Revises: 0121_travel_tag_definition
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from cipher.datastores.postgres.tables.access import VISIBILITY, policy_sql
from cipher.datastores.postgres.tables.changes import touch_trigger_sql

revision: str = "0122_emblem"
down_revision: str | None = "0121_travel_tag_definition"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DESCRIPTION = "A logo, crest, seal, patch or flag that identifies an organization or a club."


def upgrade() -> None:
    """Create `emblem` and `emblem_match`, emblem's access policies, change triggers and the `emblem` tag."""
    op.create_table(
        "emblem",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("image_id", sa.String(), sa.ForeignKey("image.id", ondelete="CASCADE"), nullable=False),
        sa.Column("dataset_ids", ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("entity_id", sa.String(), sa.ForeignKey("entity.id", ondelete="SET NULL"), nullable=True),
        sa.Column("bounding_box", JSONB(), nullable=False),
        sa.Column("detector_model", sa.String(), nullable=True),
        sa.Column("detection_confidence", sa.Float(), nullable=True),
        sa.Column("perceptual_hash", sa.String(16), nullable=True),
        sa.Column("wordmark", sa.Text(), nullable=True),
        sa.Column("suggested_owner", sa.Text(), nullable=True),
        sa.Column("embedding", Vector(512), nullable=True),
        sa.Column("embedding_model", sa.String(), nullable=True),
        sa.Column("assignment_method", sa.String(9), nullable=True),
        sa.Column("assignment_confidence", sa.Float(), nullable=True),
        sa.Column("is_representative", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("date_rejected", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_method", sa.String(9), nullable=True),
        sa.Column("rejection_confidence", sa.Float(), nullable=True),
        sa.Column("date_created", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("date_updated", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("date_rejected IS NULL OR entity_id IS NULL", name="ck_emblem_rejected_unassigned"),
        sa.CheckConstraint("NOT is_representative OR entity_id IS NOT NULL", name="ck_emblem_representative_owner"),
        sa.CheckConstraint("NOT is_primary OR is_representative", name="ck_emblem_primary_representative"),
    )
    op.execute("CREATE UNIQUE INDEX uq_emblem_image_box ON emblem (image_id, md5(bounding_box::text))")
    op.create_index("ix_emblem_dataset_ids", "emblem", ["dataset_ids"], postgresql_using="gin")
    op.create_index("ix_emblem_entity_id", "emblem", ["entity_id"])
    op.create_index("ix_emblem_perceptual_hash", "emblem", ["perceptual_hash"])
    op.create_index(
        "uq_emblem_primary_per_entity", "emblem", ["entity_id"], unique=True, postgresql_where=sa.text("is_primary")
    )
    op.create_table(
        "emblem_match",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("emblem_id", sa.String(), sa.ForeignKey("emblem.id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(), nullable=False),
        sa.Column("similarity_score", sa.Float(), nullable=False),
        sa.Column("match_method", sa.String(10), nullable=False),
        sa.Column("status", sa.String(9), nullable=False, server_default="PENDING"),
        sa.Column("reviewed_by", sa.String(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("date_created", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("date_updated", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("emblem_id", "entity_id", name="uq_emblem_match_emblem_entity"),
    )
    op.create_index("ix_emblem_match_entity_id", "emblem_match", ["entity_id"])
    op.create_index(
        "ix_emblem_match_pending", "emblem_match", ["status"], postgresql_where=sa.text("status = 'PENDING'")
    )
    # This table's policies only: re-running every table's locks tables a running pipeline may hold.
    visible, check_insert = VISIBILITY["emblem"]
    for statement in policy_sql("emblem", visible, check_insert=check_insert):
        op.execute(statement)
    for table in ("emblem", "emblem_match"):
        for statement in touch_trigger_sql(table, "date_updated"):
            op.execute(statement)
    op.execute(
        sa.text(
            "INSERT INTO tag_definition (id, target_type, name, description, icon) "
            "VALUES (gen_random_uuid()::text, 'CONTENT', 'emblem', :description, 'shield') "
            "ON CONFLICT (target_type, lower(name::text)) DO UPDATE "
            "SET description = excluded.description, icon = excluded.icon, date_updated = now()"
        ).bindparams(description=_DESCRIPTION)
    )


def downgrade() -> None:
    """Drop the emblem tables (the `emblem` tag definition stays)."""
    op.drop_table("emblem_match")
    op.drop_table("emblem")
