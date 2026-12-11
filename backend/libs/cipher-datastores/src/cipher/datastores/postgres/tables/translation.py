from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from cipher.datastores.postgres.tables.base import Base


class TranslationTable(Base):
    """One segment's translation, keyed by the hash of its normalized text and target language.

    Shared across datasets: the same paragraph in two datasets is one row. Lookups start from text the
    caller can already read; listings (the review list) go through `dataset_ids`, the datasets the text
    was translated for. See `cipher.schemas.content.translation`.
    """

    __tablename__ = "translation"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    source_language: Mapped[str | None] = mapped_column(String(8), nullable=True)
    target_language: Mapped[str] = mapped_column(String(8), nullable=False)
    text_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_translated: Mapped[str] = mapped_column(Text, nullable=False)
    text_machine: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str] = mapped_column(String, nullable=False)
    dataset_ids: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False, default=list)
    issues: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    is_corrected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    corrected_by: Mapped[str | None] = mapped_column(String, nullable=True)
    date_created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    date_corrected: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
