from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, PrimaryKeyConstraint, String, func, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from cipher.datastores.postgres.tables.base import Base


class EntityEvidenceTable(Base):
    """Each entity's mentions in a dataset, counted ahead of time.

    Entity lists filter and sort on these without totalling millions of mentions per request. Purely derived from `mention`. A statement trigger on `mention` marks every (dataset, entity) it touches
    `is_stale`; `refresh_entity_evidence` recounts them (each resolution run, and a request for the few an
    analyst just changed). `visible_*` leave out mail the client filed under promotions / updates / social /
    forums (`HIDEABLE_SOURCE_TAGS`), as `name_group` does.
    """

    __tablename__ = "entity_evidence"

    dataset_id: Mapped[str] = mapped_column(String, ForeignKey("dataset.id", ondelete="CASCADE"), nullable=False)
    entity_id: Mapped[str] = mapped_column(String, ForeignKey("entity.id", ondelete="CASCADE"), nullable=False)
    mention_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    file_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_correspondent: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    visible_mention_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    visible_file_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    visible_is_correspondent: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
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
        PrimaryKeyConstraint("dataset_id", "entity_id", name="pk_entity_evidence"),
        Index("ix_entity_evidence_entity", "entity_id"),
        Index("ix_entity_evidence_extractors", "extractors", postgresql_using="gin"),
        Index("ix_entity_evidence_stale", "dataset_id", postgresql_where=text("is_stale")),
        Index("ix_entity_evidence_mentions", "dataset_id", text("mention_count DESC")),
        Index("ix_entity_evidence_visible_mentions", "dataset_id", text("visible_mention_count DESC")),
    )
