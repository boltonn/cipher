from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    ColumnElement,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    cast,
    func,
    or_,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cipher.datastores.postgres.tables.base import Base
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.schemas.graph.ontology import EntitySource, EntityType

if TYPE_CHECKING:
    from cipher.datastores.postgres.tables.person import PersonTable


TRIGRAM_INDEXED_TYPES = (EntityType.PERSON.name, EntityType.ORGANIZATION.name)
"""Entity types (stored names) with a trigram name index of their own: `ix_entity_name_trgm_<type>`."""


class EntityTable(Base):
    """The thin supertype node of the knowledge graph.

    Holds what every type shares (name, aliases, tags, notes, source, review state, datasets).
    Person, organization, selector and group entities each have exactly one detail row with their
    own fields; location and event rows are data that an entity may point at. Mentions and
    relationships reference `entity.id`. See docs/proposals/entity-tables.md.
    """

    __tablename__ = "entity"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid4()))

    dataset_ids: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list, server_default="{}")
    """Every dataset or deck this belongs to; a member of any one can see it (row-level security)."""
    entity_type: Mapped[EntityType] = mapped_column(Enum(EntityType, native_enum=False), nullable=False)

    display_name: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    display_name_normalized: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    aliases: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    notes: Mapped[str | None] = mapped_column(String, nullable=True)

    source: Mapped[EntitySource] = mapped_column(
        Enum(EntitySource, native_enum=False), nullable=False, default=EntitySource.EXTRACTION
    )
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    is_provisional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    """Auto-created by the resolver, not yet merged into another entity or promoted."""
    is_display_name_set: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    """An analyst set the display name; resolution never re-picks it (`cipher.names.pick_display_name`)."""

    is_type_set: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    """An analyst changed the type; resolution keeps it for every mention of the name."""

    """`graph-analytics` results per `<projection>:<dataset_id>` (`NodeMetrics`), replaced on each run."""

    person_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("person.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    location_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("location.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    event_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("event.id", ondelete="CASCADE"), nullable=True, unique=True
    )
    """Set (to the entity's own id) when an analyst added this event to the graph; deleting the event drops the node."""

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

    person: Mapped["PersonTable | None"] = relationship(
        back_populates="entity", lazy="select", foreign_keys=[person_id]
    )

    __table_args__ = (
        Index(
            "ix_entity_name_trgm",
            "display_name_normalized",
            postgresql_using="gin",
            postgresql_ops={"display_name_normalized": "gin_trgm_ops"},
        ),
        # One per type name resolution scores: a name's candidates are of its own type, and selectors
        # (most entities, addresses mostly) would otherwise fill the trigram scan (5x slower on Enron).
        *(
            Index(
                f"ix_entity_name_trgm_{entity_type.lower()}",
                "display_name_normalized",
                postgresql_using="gin",
                postgresql_ops={"display_name_normalized": "gin_trgm_ops"},
                postgresql_where=text(f"entity_type = '{entity_type}'"),
            )
            for entity_type in TRIGRAM_INDEXED_TYPES
        ),
        Index("ix_entity_dataset_ids", "dataset_ids", postgresql_using="gin"),
        Index("ix_entity_tags_gin", "tags", postgresql_using="gin"),
        Index("ix_entity_provisional", "entity_type", postgresql_where=text("is_provisional")),
    )


def is_canonical_entity(entity=EntityTable) -> ColumnElement[bool]:
    """SQL test for a canonical entity: not `is_provisional` (merged into, promoted, analyst-made or a place).

    Takes the table or an alias's ``.c``.
    """
    return entity.is_provisional.is_(False)


def resolvable_in(dataset_id: str, entity=EntityTable) -> ColumnElement[bool]:
    """Entities a mention in this dataset may resolve to: ones in the dataset, or in an open deck (the gazetteer).

    Anything else would carry knowledge across datasets without a person who can see both deciding
    it (docs/access-control.md §2). Takes the table or an alias's ``.c``.
    """
    open_ids = select(func.array_agg(DatasetTable.id)).where(DatasetTable.is_open).scalar_subquery()
    return or_(
        entity.dataset_ids.contains(cast([dataset_id], ARRAY(Text))),
        entity.dataset_ids.overlap(cast(func.coalesce(open_ids, cast([], ARRAY(Text))), ARRAY(Text))),
    )
