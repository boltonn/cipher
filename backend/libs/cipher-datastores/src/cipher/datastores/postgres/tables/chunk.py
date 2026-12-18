from datetime import UTC, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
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
from sqlalchemy.dialects.postgresql import ARRAY, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from cipher.datastores.postgres.tables.base import Base
from cipher.datastores.postgres.tables.columns import dataset_ids_column
from cipher.datastores.postgres.vectors import quantized_index

# CLIR multilingual text embedding (Jina). Kept local to the table like
# IMAGE_EMBEDDING_DIMENSION; must match the model the embed pipeline uses.
CHUNK_EMBEDDING_DIMENSION = 1024


COPY_ARRAY_COLUMNS = (
    "sender_addresses",
    "recipient_addresses",
    "source_tags",
    "message_states",
    "source_tags_all",
    "message_states_all",
)


def _string_array() -> Mapped[list[str]]:
    return mapped_column(ARRAY(Text), nullable=False, default=list, server_default=sa_text("'{}'"))


class ChunkTable(Base):
    """One embedded slice of an extracted text -- the retrieval unit, stored once per text.

    Identity + span + the searchable copy (`text`, `embedding`, and, only for the
    `core` keyword ranker, `text_tsv`). Every `mention` joins here via
    `mention.chunk_id`. `id` is deterministic -- `cipher.schemas.content.search.chunk_id_for`
    over the text id -- so a re-embed upserts, and every file and dataset holding the text
    shares the row.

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

    text_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("extracted_text.id", ondelete="CASCADE"), nullable=True, index=True
    )
    """The text this slice comes from; every file holding that text shares the chunk."""
    sha256: Mapped[str | None] = mapped_column(String, nullable=True)
    """For a summary of a file without text (a photo, code): the bytes it describes, shared by every copy."""
    dataset_ids: Mapped[list[str]] = dataset_ids_column()
    """Every dataset holding a copy of the text (its `extracted_text.dataset_ids`)."""
    filetype_groups: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default=sa_text("'{}'")
    )
    """The `filetype_group`s of the files holding the text (almost always one)."""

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

    # When the content was written (email `date_sent` / document `date_content_created`) -- the
    # earliest copy's, copied from `file.metadata` so browse ordering + date filters read an
    # indexed column instead of detoasting that JSONB per chunk.
    date_content: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The range over every copy's content date: an index-safe pre-filter for date filters, which a copy
    # must then pass itself (copies of one text can differ in date).
    date_content_min: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    date_content_max: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Copy-level filter fields as the union over the text's copies (`*_all`: on every copy, for excludes),
    # filtered on-row next to the vector / BM25 index; that one copy matches them all is checked after.
    # Addresses are normalized email / phone values (not entity ids), so resolution never rewrites chunks.
    sender_addresses: Mapped[list[str]] = _string_array()
    recipient_addresses: Mapped[list[str]] = _string_array()
    source_tags: Mapped[list[str]] = _string_array()
    message_states: Mapped[list[str]] = _string_array()
    source_tags_all: Mapped[list[str]] = _string_array()
    message_states_all: Mapped[list[str]] = _string_array()
    date_created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    __table_args__ = (
        Index("ix_chunk_text_offset", "text_id", "start_offset"),
        Index("ix_chunk_dataset_ids", "dataset_ids", postgresql_using="gin"),
        Index("ix_chunk_filetype_groups", "filetype_groups", postgresql_using="gin"),
        Index("ix_chunk_date_content", sa_text("date_content DESC NULLS LAST")),
        Index("ix_chunk_date_content_range", "date_content_min", "date_content_max"),
        *(Index(f"ix_chunk_{column}", column, postgresql_using="gin") for column in COPY_ARRAY_COLUMNS),
        quantized_index("ix_chunk_embedding_bq", column="embedding", dims=CHUNK_EMBEDDING_DIMENSION),
        Index("ix_chunk_text_tsv", "text_tsv", postgresql_using="gin"),
        Index("ix_chunk_translation_ids", "translation_ids", postgresql_using="gin"),
        Index("ix_chunk_summary_text", "text_id", postgresql_where=sa_text("is_summary")),
        Index("ix_chunk_sha256", "sha256", postgresql_where=sa_text("sha256 IS NOT NULL")),
        CheckConstraint("num_nonnulls(text_id, sha256) = 1", name="ck_chunk_text_or_bytes"),
        CheckConstraint("sha256 IS NULL OR is_summary", name="ck_chunk_bytes_only_summary"),
    )
