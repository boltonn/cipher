from datetime import UTC, datetime
from uuid import uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import Boolean, CheckConstraint, DateTime, Enum, Float, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import text

from cipher.datastores.postgres.tables.base import Base
from cipher.datastores.postgres.tables.columns import dataset_ids_column
from cipher.schemas.content.image import IMAGE_EMBEDDING_DIMENSION
from cipher.schemas.identity.emblem import EmblemAssignmentMethod


class EmblemTable(Base):
    """A logo, crest, seal, patch or flag in one image content; assigned to an organization or club group."""

    __tablename__ = "emblem"

    date_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=False
    )
    """When the row last changed (set by the `cipher_touch` trigger); read models sync from it."""

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid4()))
    image_id: Mapped[str] = mapped_column(String, ForeignKey("image.id", ondelete="CASCADE"), nullable=False)
    dataset_ids: Mapped[list[str]] = dataset_ids_column()
    """Its image's datasets."""
    entity_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("entity.id", ondelete="SET NULL"), nullable=True, index=True
    )

    bounding_box: Mapped[dict] = mapped_column(JSONB, nullable=False)
    detector_model: Mapped[str | None] = mapped_column(String, nullable=True)
    detection_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    perceptual_hash: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    look_alike_group: Mapped[str | None] = mapped_column(String, nullable=True)
    wordmark: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggested_owner: Mapped[str | None] = mapped_column(Text, nullable=True)

    embedding: Mapped[list[float] | None] = mapped_column(Vector(IMAGE_EMBEDDING_DIMENSION), nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String, nullable=True)

    assignment_method: Mapped[EmblemAssignmentMethod | None] = mapped_column(
        Enum(EmblemAssignmentMethod, native_enum=False), nullable=True
    )
    assignment_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_representative: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    date_rejected: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejection_method: Mapped[EmblemAssignmentMethod | None] = mapped_column(
        Enum(EmblemAssignmentMethod, native_enum=False), nullable=True
    )
    rejection_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)

    date_created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    __table_args__ = (
        Index("uq_emblem_image_box", "image_id", text("md5(bounding_box::text)"), unique=True),
        Index("ix_emblem_dataset_ids", "dataset_ids", postgresql_using="gin"),
        Index("uq_emblem_primary_per_entity", "entity_id", unique=True, postgresql_where=text("is_primary")),
        CheckConstraint("date_rejected IS NULL OR entity_id IS NULL", name="ck_emblem_rejected_unassigned"),
        CheckConstraint("NOT is_representative OR entity_id IS NOT NULL", name="ck_emblem_representative_owner"),
        CheckConstraint("NOT is_primary OR is_representative", name="ck_emblem_primary_representative"),
    )
