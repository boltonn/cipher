"""The keyword (BM25) index holds `chunk.date_content_min` / `date_content_max`, so a date range is filtered inside it.

Outside the index pg_search checks each keyword match's table row once per date bound: "gas" limited to six
months of Enron ran for over ten minutes and ignored cancellation. Rebuilds the index where pg_search has one.

Revision ID: 0135_bm25_content_dates
Revises: 0134_email_title_trgm
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

from cipher.datastores.postgres.repositories.chunk_retrieval import BM25_INDEX_SQL

revision: str = "0135_bm25_content_dates"
down_revision: str | None = "0134_email_title_trgm"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_HAS_INDEX = "SELECT 1 FROM pg_indexes WHERE indexname = 'ix_chunk_text_bm25'"


def upgrade() -> None:  # noqa: D103
    if op.get_bind().exec_driver_sql(_HAS_INDEX).first() is None:
        return  # no pg_search (core full-text) or no chunks indexed yet: `ensure_schema` builds it with the dates
    op.execute("DROP INDEX ix_chunk_text_bm25")
    op.execute(BM25_INDEX_SQL)


def downgrade() -> None:
    """Keeps the index: the dates in it change no result."""
