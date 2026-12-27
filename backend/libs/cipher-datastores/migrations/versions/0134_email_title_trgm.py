"""A trigram index on email subjects: the conversation view's same-subject lookup scanned every email (1 s on Enron).

Revision ID: 0134_email_title_trgm
Revises: 0133_enrichment_dataset_id
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0134_email_title_trgm"
down_revision: str | None = "0133_enrichment_dataset_id"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_file_email_title_trgm ON file "
        "USING gin (lower(metadata->>'title') gin_trgm_ops) WHERE filetype_group = 'email'"
    )


def downgrade() -> None:  # noqa: D103
    op.execute("DROP INDEX IF EXISTS ix_file_email_title_trgm")
