from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from geoalchemy2 import Geometry
from sqlalchemy import DateTime, Enum, Float, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from cipher.datastores.postgres.tables.base import Base
from cipher.schemas.graph.ontology import LocationSource, SelectorType

FILE_SOURCE_UNIQUE_WHERE = "source <> 'COORDINATE_MENTION' AND parent_id IS NULL"


class LocationTable(Base):
    """A located thing from any source: a point, route or area (mirrors shadowbot's `location`).

    Standalone: a row may hang off a source `file` (a photo's EXIF GPS), a
    resolved knowledge-graph entity (`entity.location_id` points here, sharing
    this row's id), both, or neither. `geom` is a generic GiST-indexed geometry;
    `latitude`/`longitude` are the denormalized representative point (none for an
    address with no fix). Child rows (`parent_id`, ordered by `sequence`) are the
    parts of a route or area and go with it on delete. `selector_type` +
    `selector_value` say whose observation it is without a graph node. A top-level
    `(file_id, source)` is unique so a re-run of an extractor upserts rather than
    duplicates.
    """

    __tablename__ = "location"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid4()))

    file_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("file.id", ondelete="SET NULL"), nullable=True, index=True
    )
    dataset_ids: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list, server_default="{}")
    """Every dataset this belongs to: the file's for an observation, its entity's for a place (kept in step)."""

    geom: Mapped[Any] = mapped_column(Geometry(geometry_type="GEOMETRY", srid=4326), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    altitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    geohash: Mapped[str | None] = mapped_column(String(12), nullable=True, index=True)
    precision_m: Mapped[float | None] = mapped_column(Float, nullable=True)

    bearing: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pitch: Mapped[float | None] = mapped_column(Float, nullable=True)
    velocity: Mapped[float | None] = mapped_column(Float, nullable=True)
    velocity_accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    horizontal_accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    vertical_accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)

    name: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    category: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    address: Mapped[str | None] = mapped_column(String, nullable=True)
    city: Mapped[str | None] = mapped_column(String, nullable=True)
    admin_area: Mapped[str | None] = mapped_column(String, nullable=True)
    country: Mapped[str | None] = mapped_column(String, nullable=True)
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    attributes: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")

    source: Mapped[LocationSource] = mapped_column(
        Enum(LocationSource, native_enum=False),
        nullable=False,
        default=LocationSource.NAME_MENTION,
        index=True,
    )
    source_id: Mapped[str | None] = mapped_column(String, nullable=True)

    date_recorded: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)

    parent_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("location.id", ondelete="CASCADE"), nullable=True, index=True
    )
    sequence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    selector_type: Mapped[SelectorType | None] = mapped_column(
        Enum(SelectorType, native_enum=False, length=32), nullable=True
    )
    selector_value: Mapped[str | None] = mapped_column(String, nullable=True)

    date_created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    date_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    __table_args__ = (
        Index("ix_location_dataset_ids", "dataset_ids", postgresql_using="gin"),
        # One top-level location per (file, source) for single-fix sources (EXIF, device
        # GPS); `coordinate_mention` is exempt -- a document can name many coordinates --
        # and so are children, the parts of a route. The column is a non-native Enum, so
        # it stores the member *name*.
        Index(
            "uq_location_file_source",
            "file_id",
            "source",
            unique=True,
            postgresql_where=text(FILE_SOURCE_UNIQUE_WHERE),
        ),
        Index(
            "ix_location_selector",
            "selector_type",
            "selector_value",
            "date_recorded",
            postgresql_where=text("selector_value IS NOT NULL"),
        ),
        Index("ix_location_geom", "geom", postgresql_using="gist"),
        Index("ix_location_source_source_id", "source", "source_id"),
        Index("ix_location_name_trgm", "name", postgresql_using="gin", postgresql_ops={"name": "gin_trgm_ops"}),
    )
