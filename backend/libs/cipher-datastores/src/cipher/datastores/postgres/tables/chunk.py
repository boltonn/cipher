from datetime import UTC, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    false as sa_false,
    func,
    text as sa_text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from cipher.datastores.postgres.tables.base import Base
from cipher.datastores.postgres.vectors import quantized_index

# CLIR multilingual text embedding (Jina). Kept local to the table like
# IMAGE_EMBEDDING_DIMENSION; must match the model the embed pipeline uses.
CHUNK_EMBEDDING_DIMENSION = 1024


class ChunkTable(Base):
    """One embedded slice of a file's extracted text -- the retrieval unit.

    Identity + span + the searchable copy (`text`, `embedding`, and, only for the
    `core` keyword ranker, `text_tsv`). Every `mention` joins here via
    `mention.chunk_id`, and the embed pipeline diffs against this row on
    re-extraction so that join survives a re-embed. `id` is deterministic --
    `cipher.schemas.content.search.chunk_id_for` -- so a re-embed upserts and
    content-identical files in a dataset share one row.

    The ranker-specific keyword index on `text` (BM25 for `pg_search`, GIN for
    `pg_bigm`/`pgroonga`) is created by `PostgresChunkRetrievalRepository`
    according to `RETRIEVAL__TEXT_RANKER`, not here -- it depends on an optional
    extension. `text_tsv` + its GIN are always created (core Postgres) and simply
    stay empty when a non-`core` ranker is active.
    """

    __tablename__ = "chunk"

    date_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
    """When the row last changed (set by the `cipher_touch` trigger); read models sync from it."""

    id: Mapped[str] = mapped_column(String, primary_key=True)

    dataset_id: Mapped[str] = mapped_column(
        String, ForeignKey("dataset.id", ondelete="CASCADE"), nullable=False, index=True
    )
    file_id: Mapped[str] = mapped_column(String, ForeignKey("file.id", ondelete="CASCADE"), nullable=False, index=True)
    sha256: Mapped[str] = mapped_column(String, nullable=False, index=True)
    filetype_group: Mapped[str] = mapped_column(String, nullable=False)

    # Files in this dataset with identical content (same sha256) that share this
    # chunk record instead of storing their own copy. Always includes `file_id`.
    # Mirrors the retrieval store's own dedup; a mention in any of these files
    # resolves to this row (the chunk<->mention join is content-keyed).
    duplicate_file_ids: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")

    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    start_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    end_offset: Mapped[int] = mapped_column(Integer, nullable=False)

    text: Mapped[str] = mapped_column(Text, nullable=False)
    # A generated description of the whole file (AI summary; later image captions) rather than a slice of
    # its text: chunk_index -1, offsets 0, searchable like any chunk but never part of the file's text.
    is_summary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=sa_false())
    generated_by: Mapped[str | None] = mapped_column(String, nullable=True)
    # Best-effort; from a detector if one runs. NOT required for search -- the
    # default pg_search ICU tokenizer is script-agnostic. Feeds result filtering,
    # the optional per-language stemmer, and display.
    language: Mapped[str | None] = mapped_column(String, nullable=True)
    # The chunk's paragraphs in English (a copy of their `translation` rows, for keyword search) and the ids of
    # the translations it was built from, so a correction rewrites every chunk holding that passage.
    text_translated: Mapped[str | None] = mapped_column(Text, nullable=True)
    translation_ids: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default=sa_text("'{}'")
    )

    embedding: Mapped[list[float] | None] = mapped_column(Vector(CHUNK_EMBEDDING_DIMENSION), nullable=True)
    # `to_tsvector('simple', unaccent(text))`, writer-populated (and backfilled at startup) whenever
    # the effective keyword ranker isn't pg_search; NULL under pg_search.
    text_tsv: Mapped[str | None] = mapped_column(TSVECTOR, nullable=True)

    # When the content was written (email `date_sent` / document `date_content_created`),
    # copied from the file's extracted-text metadata so browse ordering + date filters
    # read an indexed column instead of detoasting that JSONB per chunk.
    date_content: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    date_created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    __table_args__ = (
        Index("ix_chunk_file_offset", "file_id", "start_offset"),
        Index("ix_chunk_dataset_date_content", "dataset_id", sa_text("date_content DESC NULLS LAST")),
        # covers browse's distinct-file total as an index-only scan
        Index("ix_chunk_dataset_group_file", "dataset_id", "filetype_group", "file_id"),
        quantized_index("ix_chunk_embedding_bq", column="embedding", dims=CHUNK_EMBEDDING_DIMENSION),
        Index("ix_chunk_text_tsv", "text_tsv", postgresql_using="gin"),
        Index("ix_chunk_translation_ids", "translation_ids", postgresql_using="gin"),
        Index(
            "ix_chunk_duplicate_file_ids",
            "duplicate_file_ids",
            postgresql_using="gin",
            postgresql_ops={"duplicate_file_ids": "jsonb_path_ops"},
        ),
        Index("ix_chunk_summary_sha256", "sha256", postgresql_where=sa_text("is_summary")),
    )
