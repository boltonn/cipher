from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, PrimaryKeyConstraint, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from cipher.datastores.postgres.tables.base import Base


class EntityGraphMetricTable(Base):
    """One entity's results from one `cipher graph-analytics` run: community, PageRank, layout, links.

    Kept off the `entity` row so a graph run (optional, and possibly over part of a dataset) doesn't mark every
    entity changed for search sync and incremental resolution. Re-derived from scratch each run.
    """

    __tablename__ = "entity_graph_metric"

    entity_id: Mapped[str] = mapped_column(String, ForeignKey("entity.id", ondelete="CASCADE"), nullable=False)
    dataset_id: Mapped[str] = mapped_column(String, ForeignKey("dataset.id", ondelete="CASCADE"), nullable=False)
    projection: Mapped[str] = mapped_column(String, nullable=False)
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False)
    date_created: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    date_updated: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        PrimaryKeyConstraint("dataset_id", "projection", "entity_id", name="pk_entity_graph_metric"),
        Index("ix_entity_graph_metric_entity", "entity_id"),
        Index("ix_entity_graph_metric_community", "dataset_id", "projection", text("(metrics->>'community')")),
        Index(
            "ix_entity_graph_metric_pagerank", "dataset_id", "projection", text("((metrics->>'pagerank')::float) DESC")
        ),
        Index("ix_entity_graph_metric_date_updated", "date_updated"),
    )
