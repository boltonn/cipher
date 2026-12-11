"""Identity documents: one row per passport / ID card / permit / visa / licence image found in a dataset.

Fields from the MRZ (every check kept with its position), the model's reading of the printed zone and
analyst corrections; `fields` holds each field's source. Row-level security follows `dataset_id`, like
mentions. See docs/proposals/identity-documents.md.

Revision ID: 0085_identity_document
Revises: 0084_file_folder_path
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from cipher.datastores.postgres.tables.access import VISIBILITY, policy_sql
from cipher.datastores.postgres.tables.changes import touch_trigger_sql

revision: str = "0085_identity_document"
down_revision: str | None = "0084_file_folder_path"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create `identity_document`, its access policies and change trigger."""
    empty_object, empty_list = sa.text("'{}'::jsonb"), sa.text("'[]'::jsonb")
    op.create_table(
        "identity_document",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("dataset_id", sa.String(), sa.ForeignKey("dataset.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("bounding_box", JSONB(), nullable=True),
        sa.Column("document_type", sa.String(), nullable=False),
        sa.Column("issuing_country", sa.String(), nullable=True),
        sa.Column("issuing_authority", sa.String(), nullable=True),
        sa.Column("document_number", sa.String(), nullable=True),
        sa.Column("personal_number", sa.String(), nullable=True),
        sa.Column("surname", sa.String(), nullable=True),
        sa.Column("given_names", sa.String(), nullable=True),
        sa.Column("surname_native", sa.String(), nullable=True),
        sa.Column("given_names_native", sa.String(), nullable=True),
        sa.Column("native_script", sa.String(), nullable=True),
        sa.Column("surname_mrz", sa.String(), nullable=True),
        sa.Column("given_names_mrz", sa.String(), nullable=True),
        sa.Column("is_name_truncated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("nationality", sa.String(), nullable=True),
        sa.Column("date_of_birth", sa.Date(), nullable=True),
        sa.Column("sex", sa.String(), nullable=True),
        sa.Column("place_of_birth", sa.String(), nullable=True),
        sa.Column("date_of_issue", sa.Date(), nullable=True),
        sa.Column("date_of_expiry", sa.Date(), nullable=True),
        sa.Column("is_specimen", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("details", JSONB(), nullable=False, server_default=empty_object),
        sa.Column("mrz_format", sa.String(), nullable=True),
        sa.Column("mrz", sa.Text(), nullable=True),
        sa.Column("is_mrz_valid", sa.Boolean(), nullable=True),
        sa.Column("mrz_checks", JSONB(), nullable=False, server_default=empty_list),
        sa.Column("mrz_repairs", JSONB(), nullable=False, server_default=empty_list),
        sa.Column("fields", JSONB(), nullable=False, server_default=empty_object),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("face_id", sa.String(), sa.ForeignKey("face.id", ondelete="SET NULL"), nullable=True),
        sa.Column("person_id", sa.String(), sa.ForeignKey("entity.id", ondelete="SET NULL"), nullable=True),
        sa.Column("is_corrected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("corrected_by", sa.String(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True),
        sa.Column("date_corrected", sa.DateTime(timezone=True), nullable=True),
        sa.Column("date_rejected", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_by", sa.String(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True),
        sa.Column("date_created", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("date_updated", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("dataset_id", "sha256", "page_number", name="uq_identity_document_dataset_image"),
    )
    op.create_index("ix_identity_document_sha256", "identity_document", ["sha256"])
    op.create_index("ix_identity_document_document_number", "identity_document", ["document_number"])
    op.create_index("ix_identity_document_person_id", "identity_document", ["person_id"])
    # This table's policies only: re-running every table's (`access_sql()`) locks `entity` and friends,
    # which a running pipeline may hold. New tables get `cipher_member` grants from default privileges.
    visible, check_insert = VISIBILITY["identity_document"]
    for statement in policy_sql("identity_document", visible, check_insert=check_insert):
        op.execute(statement)
    for statement in touch_trigger_sql("identity_document", "date_updated"):
        op.execute(statement)


def downgrade() -> None:
    """Drop `identity_document` (people and selectors it created stay)."""
    op.drop_table("identity_document")
