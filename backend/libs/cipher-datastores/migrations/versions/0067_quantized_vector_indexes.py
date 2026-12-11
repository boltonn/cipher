"""Vector indexes on binary codes: pgvector's counterpart to Elasticsearch BBQ.

The float HNSW indexes on `chunk`, `face` and `image` become HNSW indexes on
`binary_quantize(embedding)::bit(n)` (Hamming distance, 32x smaller). Queries take a shortlist from
them and re-rank it exactly on the stored float vectors (`postgres/vectors.py`).

Revision ID: 0067_quantized_vector_indexes
Revises: 0066_enrichment_change_column
Create Date: 2026-11-23
"""

from collections.abc import Sequence

from alembic import op

from cipher.datastores.postgres.vectors import quantized_index_sql

revision: str = "0067_quantized_vector_indexes"
down_revision: str | None = "0066_enrichment_change_column"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEXES = (
    ("chunk", "ix_chunk_embedding_hnsw", "ix_chunk_embedding_bq", 1024, "vector_cosine_ops"),
    ("face", "hnsw_index_face_embedding", "ix_face_embedding_bq", 512, "vector_ip_ops"),
    ("image", "hnsw_index_image_embedding", "ix_image_embedding_bq", 512, "vector_ip_ops"),
)


def upgrade() -> None:
    for table, old, new, dims, _ in _INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {old}")
        op.execute(quantized_index_sql(new, table=table, column="embedding", dims=dims))


def downgrade() -> None:
    for table, old, new, _, ops in _INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {new}")
        op.execute(
            f"CREATE INDEX IF NOT EXISTS {old} ON {table} USING hnsw (embedding {ops}) WITH (m = 16, ef_construction = 64)"
        )
