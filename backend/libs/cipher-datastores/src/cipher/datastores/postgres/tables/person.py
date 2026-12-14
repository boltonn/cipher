from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import ARRAY, Date, DateTime, Enum, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cipher.datastores.postgres.tables.base import Base
from cipher.schemas._base.common import Sex

if TYPE_CHECKING:
    from cipher.datastores.postgres.tables.entity import EntityTable
    from cipher.datastores.postgres.tables.face import FaceTable


class PersonTable(Base):
    """The person-only fields of a person entity (`person.id == entity.id`).

    Every person entity has exactly one row, created with it. Name, aliases, notes, tags, review state
    and source live on `entity`; faces reference the person. There is no centroid embedding here --
    matching is done against a person's representative faces (see `FaceTable.is_representative`).
    """

    __tablename__ = "person"
    __table_args__ = (
        Index("ix_person_date_of_birth", "date_of_birth", postgresql_where=text("date_of_birth IS NOT NULL")),
    )

    id: Mapped[str] = mapped_column(String, ForeignKey("entity.id", ondelete="CASCADE"), primary_key=True)

    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)
    sex: Mapped[Sex | None] = mapped_column(Enum(Sex, native_enum=False), nullable=True)
    place_of_birth: Mapped[str | None] = mapped_column(String, nullable=True)
    nationalities: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default=text("'{}'")
    )

    date_created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    date_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    faces: Mapped[list["FaceTable"]] = relationship(back_populates="person", lazy="select")
    entity: Mapped["EntityTable"] = relationship(
        back_populates="person", uselist=False, lazy="select", foreign_keys="EntityTable.person_id"
    )
