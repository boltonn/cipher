from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, PrimaryKeyConstraint, String, Text, func, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from cipher.datastores.postgres.tables.base import Base


class NameGroupTable(Base):
    """The Resolve queue's rows, counted ahead of time: one per unresolved name in a dataset.

    Purely derived from `mention` (unresolved `name` mentions by `normalized_value`), so the queue
    pages without aggregating millions of mentions per request. A statement trigger on `mention`
    marks every name it touches `is_stale` (no write path can forget); `refresh_name_groups`
    recounts stale names -- each resolution run does all of a dataset's, a request the few an
    analyst just changed. `visible_*` are the same figures with mail the client filed under
    promotions / updates / social / forums left out (`HIDEABLE_SOURCE_TAGS`).
    """

    __tablename__ = "name_group"

    dataset_id: Mapped[str] = mapped_column(String, ForeignKey("dataset.id", ondelete="CASCADE"), nullable=False)
    normalized_value: Mapped[str] = mapped_column(String, nullable=False)
    surface: Mapped[str | None] = mapped_column(String, nullable=True)
    mention_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    file_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_correspondent: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    sample_context: Mapped[str | None] = mapped_column(Text, nullable=True)
    sample_surface: Mapped[str | None] = mapped_column(String, nullable=True)
    visible_surface: Mapped[str | None] = mapped_column(String, nullable=True)
    visible_mention_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    visible_file_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    visible_is_correspondent: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    visible_sample_context: Mapped[str | None] = mapped_column(Text, nullable=True)
    visible_sample_surface: Mapped[str | None] = mapped_column(String, nullable=True)
    is_ambiguous: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    """Could be several entities (`Wexley`: two people): kept out of the queue, its suggestions kept."""
    ambiguity_reviewed_by: Mapped[str | None] = mapped_column(
        String, ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    """The analyst who marked it ambiguous or reopened it; None when resolution decided (and may again)."""
    extractors: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False, server_default=text("'{}'"))
    """The extractors that found its mentions (`mention.extractor`: email_headers, signature, nerd...)."""
    is_stale: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    date_updated: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    """When this row was last rewritten: recounted, or its flags set (search sync reads this)."""
    date_mentions_changed: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    """When a mention it counts was last added, removed or re-linked (set by the `mention` trigger)."""

    __table_args__ = (
        PrimaryKeyConstraint("dataset_id", "normalized_value", name="pk_name_group"),
        Index("ix_name_group_stale", "dataset_id", postgresql_where="is_stale"),
        Index(
            "ix_name_group_name_trgm",
            "normalized_value",
            postgresql_using="gin",
            postgresql_ops={"normalized_value": "gin_trgm_ops"},
        ),
        Index("ix_name_group_extractors", "extractors", postgresql_using="gin"),
        Index(
            "ix_name_group_rank",
            "dataset_id",
            text("is_correspondent DESC"),
            text("file_count DESC"),
            text("mention_count DESC"),
            postgresql_where="mention_count > 0",
        ),
        Index(
            "ix_name_group_visible_rank",
            "dataset_id",
            text("visible_is_correspondent DESC"),
            text("visible_file_count DESC"),
            text("visible_mention_count DESC"),
            postgresql_where="visible_mention_count > 0",
        ),
    )
