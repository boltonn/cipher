"""Pages of an entity with 100,000+ mentions open in under a second.

- `ix_file_text_copies` finds a text's earliest copy without reading its files (replaces `ix_file_text_id`).
- `ix_mention_entity_date` reads an entity's newest mentions first (replaces `ix_mention_entity`).
- `cipher_restricted_evidence` reads an entity's mentions only if a dataset outside the reader's holds some.

Revision ID: 0144_large_entity_pages
Revises: 0143_file_page_indexes
Create Date: 2026-12-28
"""

from collections.abc import Sequence

from alembic import op

from cipher.datastores.postgres.tables.access import RESTRICTED_EVIDENCE_FUNCTION

revision: str = "0144_large_entity_pages"
down_revision: str | None = "0143_file_page_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.create_index(
        "ix_file_text_copies",
        "file",
        ["text_id", "date_created", "id"],
        postgresql_include=["dataset_id"],
        if_not_exists=True,
    )
    op.drop_index("ix_file_text_id", table_name="file")
    op.create_index("ix_mention_entity_date", "mention", ["entity_id", "date_created"])
    op.drop_index("ix_mention_entity", table_name="mention")
    op.execute(RESTRICTED_EVIDENCE_FUNCTION)


def downgrade() -> None:  # noqa: D103
    op.create_index("ix_mention_entity", "mention", ["entity_id"])
    op.drop_index("ix_mention_entity_date", table_name="mention")
    op.create_index("ix_file_text_id", "file", ["text_id"])
    op.drop_index("ix_file_text_copies", table_name="file")
