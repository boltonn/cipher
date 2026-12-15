from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import DateTime, Enum, Float, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from cipher.datastores.postgres.tables.base import Base
from cipher.schemas._base.common import ModelTagType
from cipher.schemas.interaction.tag import TagSourceType, TagTargetType


class TagTable(Base):
    """One source's decision about one tag on one target -- the source of truth for tags.

    `target_id` is polymorphic (a sha256 for content, else an entity / event id), so there
    is no FK; deletes of the target purge rows explicitly. The `tags` / `negative_tags` /
    `tag_scores` columns elsewhere are read copies rebuilt from here.
    """

    __tablename__ = "tag"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid4()))
    target_type: Mapped[TagTargetType] = mapped_column(Enum(TagTargetType, native_enum=False), nullable=False)
    target_id: Mapped[str] = mapped_column(String, nullable=False)
    tag: Mapped[str] = mapped_column(String, nullable=False)
    label: Mapped[ModelTagType | None] = mapped_column(Enum(ModelTagType, native_enum=False), nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_type: Mapped[TagSourceType] = mapped_column(Enum(TagSourceType, native_enum=False), nullable=False)
    source_name: Mapped[str] = mapped_column(String, nullable=False)
    date_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )

    __table_args__ = (
        UniqueConstraint("target_type", "target_id", "tag", "source_type", "source_name", name="uq_tag"),
        Index("ix_tag_target", "target_type", "target_id"),
        # Predicted-tag filters ("scored >= x for tag t") are an index range scan.
        Index(
            "ix_tag_score",
            "target_type",
            "tag",
            "score",
            postgresql_where=text("score IS NOT NULL"),
        ),
    )


class TagDefinitionTable(Base):
    """Every tag for a kind of target in one place: built-in, described, or only applied so far.

    A row is added the first time anything applies a tag; analysts describe it. Built-in tags are seeded rows,
    but their description, icon and step live in code (`BUILT_IN_TAGS`) and win in the app.
    """

    __tablename__ = "tag_definition"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid4()))
    target_type: Mapped[TagTargetType] = mapped_column(Enum(TagTargetType, native_enum=False), nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    icon: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_by: Mapped[str | None] = mapped_column(
        String, ForeignKey("user.id", ondelete="SET NULL"), nullable=True, comment="Who first applied or described it"
    )
    date_created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    date_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC)
    )

    __table_args__ = (Index("uq_tag_definition_name", "target_type", text("lower(name)"), unique=True),)
