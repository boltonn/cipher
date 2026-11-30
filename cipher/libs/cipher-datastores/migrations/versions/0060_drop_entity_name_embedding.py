"""Drop `entity.name_embedding` and its HNSW index: nothing ever wrote it.

Name matching is the CPU stack (exact, transliterated, phonetic, trigram, name structure); an
embedding of the name added no signal it didn't. Embeddings of an entity's connections live in
graph analytics (docs/graph-analytics.md), not here.

Revision ID: 0060_drop_entity_name_embedding
Revises: 0059_entity_graph_metrics
Create Date: 2026-11-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0060_drop_entity_name_embedding"
down_revision: str | None = "0059_entity_graph_metrics"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Drop the index, then the column."""
    op.execute("DROP INDEX IF EXISTS hnsw_index_entity_name_embedding")
    op.drop_column("entity", "name_embedding")


def downgrade() -> None:
    """Restore the empty column and its index."""
    op.add_column("entity", sa.Column("name_embedding", Vector(1024), nullable=True))
    op.create_index(
        "hnsw_index_entity_name_embedding",
        "entity",
        ["name_embedding"],
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"name_embedding": "vector_cosine_ops"},
    )
