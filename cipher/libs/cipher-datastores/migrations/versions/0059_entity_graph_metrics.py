"""`entity.graph_metrics`: per-projection results of `cipher graph-analytics`.

Keyed `<projection>:<dataset_id>` so one entity seen in several datasets keeps each
dataset's community, centrality, layout and outlier score apart.

Revision ID: 0059_entity_graph_metrics
Revises: 0058_signature_has_selector
Create Date: 2026-11-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0059_entity_graph_metrics"
down_revision: str | None = "0058_signature_has_selector"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("entity", sa.Column("graph_metrics", JSONB, nullable=False, server_default="{}"))
    op.create_index("ix_entity_graph_metrics_gin", "entity", ["graph_metrics"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("ix_entity_graph_metrics_gin", table_name="entity")
    op.drop_column("entity", "graph_metrics")
