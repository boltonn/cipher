from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import Boolean, ColumnElement, DateTime, Enum, ForeignKey, Index, String, Text, cast, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cipher.datastores.postgres.tables.base import Base
from cipher.schemas.graph.ontology import EntitySource, EntityType

if TYPE_CHECKING:
    from cipher.datastores.postgres.tables.person import PersonTable


class EntityTable(Base):
    """The thin supertype node of the knowledge graph.

    Type-specific detail lives in a 1:1 row in `organization` / `location` /
    `selector` / the legacy `person` table, reached via `entity_id`. Mentions
    and relationships reference `entity.id`.
    """

    __tablename__ = "entity"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid4()))

    dataset_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("dataset.id", ondelete="CASCADE"), nullable=True, index=True
    )
    dataset_ids: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list, server_default="{}")
    """Every dataset or deck this belongs to; a member of any one can see it (row-level security)."""
    entity_type: Mapped[EntityType] = mapped_column(Enum(EntityType, native_enum=False), nullable=False)

    display_name: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    display_name_normalized: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    aliases: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    notes: Mapped[str | None] = mapped_column(String, nullable=True)

    source: Mapped[EntitySource] = mapped_column(
        Enum(EntitySource, native_enum=False), nullable=False, default=EntitySource.EXTRACTION
    )
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)

    graph_metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    """`graph-analytics` results per `<projection>:<dataset_id>` (`NodeMetrics`), replaced on each run."""

    person_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("person.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    location_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("location.id", ondelete="SET NULL"), nullable=True, unique=True
    )

    date_created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    date_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        index=True,
    )

    person: Mapped["PersonTable | None"] = relationship(back_populates="entity", lazy="select")

    __table_args__ = (
        Index(
            "ix_entity_name_trgm",
            "display_name_normalized",
            postgresql_using="gin",
            postgresql_ops={"display_name_normalized": "gin_trgm_ops"},
        ),
        Index("ix_entity_dataset_type", "dataset_id", "entity_type"),
        Index("ix_entity_dataset_ids", "dataset_ids", postgresql_using="gin"),
        Index("ix_entity_tags_gin", "tags", postgresql_using="gin"),
        Index("ix_entity_graph_metrics_gin", "graph_metrics", postgresql_using="gin"),
    )


def is_canonical_entity(entity=EntityTable) -> ColumnElement[bool]:
    """SQL test for a canonical entity -- bridged to a person / location, or analyst-made.

    Everything else is *provisional*: minted by `resolve-entities` for a name group
    with no match, awaiting a merge into a canonical entity or promotion. Takes the
    table or an alias's ``.c``.
    """
    return or_(
        entity.person_id.is_not(None),
        entity.location_id.is_not(None),
        entity.source == EntitySource.MANUAL,
    )


def resolvable_in(dataset_id: str, entity=EntityTable) -> ColumnElement[bool]:
    """Entities a mention in this dataset may resolve to: ones in the dataset, or in an open deck (the gazetteer).

    Anything else would carry knowledge across datasets without a person who can see both deciding
    it (docs/access-control.md §2). Takes the table or an alias's ``.c``.
    """
    from cipher.datastores.postgres.tables.dataset import DatasetTable

    open_ids = select(func.array_agg(DatasetTable.id)).where(DatasetTable.is_open).scalar_subquery()
    return or_(
        entity.dataset_ids.contains(cast([dataset_id], ARRAY(Text))),
        entity.dataset_ids.overlap(cast(func.coalesce(open_ids, cast([], ARRAY(Text))), ARRAY(Text))),
    )
