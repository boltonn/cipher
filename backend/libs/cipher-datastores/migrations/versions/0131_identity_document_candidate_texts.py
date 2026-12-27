"""`extracted_text.is_identity_document_candidate`: the text holds an MRZ or reads like an identity document.

Set once per text, so what reading identity documents will take can be counted before it runs. Null until checked.

Revision ID: 0131_identity_document_candidate
Revises: 0130_release_faces_on_delete
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0131_identity_document_candidate"
down_revision: str | None = "0130_release_faces_on_delete"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.add_column("extracted_text", sa.Column("is_identity_document_candidate", sa.Boolean(), nullable=True))


def downgrade() -> None:  # noqa: D103
    op.drop_column("extracted_text", "is_identity_document_candidate")
