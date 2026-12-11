from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from cipher.datastores.postgres.tables.base import Base


class VehicleTable(Base):
    """The vehicle-only fields of a vehicle entity (1:1, keyed by the entity id).

    Its plate is a `license_plate` selector the vehicle `has_selector`, not a column here.
    """

    __tablename__ = "vehicle"

    entity_id: Mapped[str] = mapped_column(String, ForeignKey("entity.id", ondelete="CASCADE"), primary_key=True)

    make: Mapped[str | None] = mapped_column(String, nullable=True)
    model: Mapped[str | None] = mapped_column(String, nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    color: Mapped[str | None] = mapped_column(String, nullable=True)
    body_type: Mapped[str | None] = mapped_column(String, nullable=True)
    """car, truck, van, motorbike, bus, boat, aircraft, ..."""
    vin: Mapped[str | None] = mapped_column(String(17), nullable=True, index=True)
    """Vehicle identification number (17 characters for road vehicles since 1981)."""

    date_created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    date_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
