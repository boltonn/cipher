from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import DateTime, Enum, Float, ForeignKey, Index, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import text

from cipher.datastores.postgres.tables.base import Base
from cipher.schemas.identity.emblem import EmblemMatchMethod, EmblemMatchStatus


class EmblemMatchTable(Base):
    """A proposed emblem-to-owner assignment awaiting (or having received) review."""

    __tablename__ = "emblem_match"

    date_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=False
    )
    """When the row last changed (set by the `cipher_touch` trigger); read models sync from it."""

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid4()))
    emblem_id: Mapped[str] = mapped_column(String, ForeignKey("emblem.id", ondelete="CASCADE"), nullable=False)
    # No FK: a reviewed decision outlives its owner, whose id still groups what it was made about.
    entity_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    similarity_score: Mapped[float] = mapped_column(Float, nullable=False)
    match_method: Mapped[EmblemMatchMethod] = mapped_column(Enum(EmblemMatchMethod, native_enum=False), nullable=False)
    status: Mapped[EmblemMatchStatus] = mapped_column(
        Enum(EmblemMatchStatus, native_enum=False), nullable=False, default=EmblemMatchStatus.PENDING
    )
    reviewed_by: Mapped[str | None] = mapped_column(String, ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    date_created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    __table_args__ = (
        UniqueConstraint("emblem_id", "entity_id", name="uq_emblem_match_emblem_entity"),
        Index("ix_emblem_match_pending", "status", postgresql_where=text("status = 'PENDING'")),
    )
