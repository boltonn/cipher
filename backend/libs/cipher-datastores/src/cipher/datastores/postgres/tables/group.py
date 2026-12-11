from datetime import UTC, datetime

from sqlalchemy import DateTime, Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from cipher.datastores.postgres.tables.base import Base
from cipher.schemas.graph.group import GroupKind


class GroupTable(Base):
    """Type-specific detail for an `entity` of type group (1:1 with `entity`, keyed by it).

    `entity_group`, not `group`: GROUP is a reserved word in SQL.
    """

    __tablename__ = "entity_group"

    entity_id: Mapped[str] = mapped_column(String, ForeignKey("entity.id", ondelete="CASCADE"), primary_key=True)
    dataset_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("dataset.id", ondelete="CASCADE"), nullable=True, index=True
    )
    kind: Mapped[GroupKind] = mapped_column(Enum(GroupKind, native_enum=False), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String, nullable=False)
    platform: Mapped[str | None] = mapped_column(String, nullable=True)
    description: Mapped[str | None] = mapped_column(String, nullable=True)

    date_created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    date_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    __table_args__ = (UniqueConstraint("dataset_id", "kind", "key", name="uq_entity_group_dataset_kind_key"),)
