"""`chunk.text_translated` + `chunk.translation_ids`: a chunk's English, searchable by keyword.

The `translation` table stays the source of truth (one row per passage, corrections there); the chunk
keeps a copy of its paragraphs' English so a keyword search finds Russian or Farsi files by their
English too, and the ids of the translations it was built from so a correction can rewrite it. The
pg_search BM25 index is dropped here and rebuilt at API start with `text_translated` as a second
text field.

Revision ID: 0082_chunk_text_translated
Revises: 0081_extracted_text_layout
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision: str = "0082_chunk_text_translated"
down_revision: str | None = "0081_extracted_text_layout"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the columns and their index; drop the BM25 index so it is rebuilt with the new field."""
    op.add_column("chunk", sa.Column("text_translated", sa.Text(), nullable=True))
    op.add_column(
        "chunk", sa.Column("translation_ids", ARRAY(sa.String()), nullable=False, server_default=sa.text("'{}'"))
    )
    op.create_index("ix_chunk_translation_ids", "chunk", ["translation_ids"], postgresql_using="gin")
    op.execute("DROP INDEX IF EXISTS ix_chunk_text_bm25")


def downgrade() -> None:
    """Drop the index and columns (the BM25 index is rebuilt without them at API start)."""
    op.execute("DROP INDEX IF EXISTS ix_chunk_text_bm25")
    op.drop_index("ix_chunk_translation_ids", table_name="chunk")
    op.drop_column("chunk", "translation_ids")
    op.drop_column("chunk", "text_translated")
