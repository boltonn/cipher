from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from cipher.datastores.postgres.tables.base import Base
from cipher.datastores.postgres.tables.columns import dataset_ids_column


class ExtractedTextTable(Base):
    """One distinct text, however many files hold it: `id` is the sha256 of `content` when first stored.

    Files point here through `file.text_id`; each copy's own metadata (email headers, document
    properties) lives on `file.metadata`; what is derived from the text is stored here, as columns
    (`TEXT_COLUMNS`) or in `metadata` (quoted blocks, tables, document structure). Everything derived from the text alone -- chunks,
    embeddings, entity spans, language, translation -- is computed once per row.
    `dataset_ids` lists every dataset holding a copy (maintained from `file`, see `cipher_content_datasets`).
    """

    __tablename__ = "extracted_text"
    __table_args__ = (
        Index("ix_extracted_text_dataset_ids", "dataset_ids", postgresql_using="gin"),
        Index(
            "ix_extracted_text_mentions_checked",
            "date_mentions_checked",
            postgresql_where=text("date_mentions_checked IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    dataset_ids: Mapped[list[str]] = dataset_ids_column()

    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_format: Mapped[str] = mapped_column(String, nullable=False, default="plain")
    extractor: Mapped[str] = mapped_column(String, nullable=False)

    metadata_: Mapped[dict | None] = mapped_column("metadata", JSONB(none_as_null=True), nullable=True)
    language: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    """ISO 639-1 language of the text, when known."""
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    image_pages: Mapped[list[int] | None] = mapped_column(ARRAY(Integer), nullable=True)
    """PDF pages with no real text layer (scans), whatever OCR ran."""
    ocr_pages: Mapped[list[int] | None] = mapped_column(ARRAY(Integer), nullable=True)
    ocr_model: Mapped[str | None] = mapped_column(String, nullable=True)
    """The OCR model that read `ocr_pages`."""
    prechunked: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    date_created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    date_last_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC)
    )
    # An analyst drew, relabelled, or deleted a mention in this text: its mentions are retraining material.
    is_mentions_corrected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    mentions_reviewed_by: Mapped[str | None] = mapped_column(
        String, ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    # An analyst checked every mention in this text ("Mark mentions checked"): a gold / retraining text.
    date_mentions_checked: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # An analyst corrected the text itself (OCR mistakes) -- pipelines never overwrite it after that.
    is_content_corrected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    content_corrected_by: Mapped[str | None] = mapped_column(
        String, ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    # Holds a machine-readable zone or reads like an identity document; null until checked.
    is_identity_document_candidate: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # `[start, end)` stretches of `content` a person wrote; re-run extractors only add mentions there.
    corrected_ranges: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # OCR'd pages' text blocks with their boxes (`PageBlock`s); an analyst can fix a block's text or box.
    layout: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
