"""Image and emblem vectors sized for `clip-vit-large-patch14` (768 numbers, was 512).

Vectors from another model can't be converted, so existing ones are cleared and their images queued to be embedded
again. Emblems get theirs back from `find-emblems`.

Revision ID: 0129_clip_large_embeddings
Revises: 0128_run_computer_startup_text
Create Date: 2026-12-25
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0129_clip_large_embeddings"
down_revision: str | None = "0128_run_computer_startup_text"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _resize(dims: int) -> None:
    op.execute("DROP INDEX IF EXISTS ix_image_embedding_bq")
    for table in ("image", "emblem"):
        op.execute(f"ALTER TABLE {table} ALTER COLUMN embedding TYPE vector({dims}) USING NULL")
        op.execute(f"UPDATE {table} SET embedding_model = NULL WHERE embedding_model IS NOT NULL")
    op.execute(
        "CREATE INDEX ix_image_embedding_bq ON image USING hnsw "
        f"((binary_quantize(embedding)::bit({dims})) bit_hamming_ops) WITH (m = 16, ef_construction = 64)"
    )
    op.execute(
        "UPDATE enrichment SET status = 'PENDING', run_id = NULL "
        "WHERE enrichment_type = 'IMAGE_EMBEDDING' AND status = 'COMPLETED'"
    )


def upgrade() -> None:  # noqa: D103
    _resize(768)


def downgrade() -> None:  # noqa: D103
    _resize(512)
