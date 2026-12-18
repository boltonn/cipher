"""Change times say what changed: graph results get their own table; precount tables name their two dates.

- `entity.graph_metrics` -> `entity_graph_metric` (one row per entity, dataset and projection). A graph-analytics
  run no longer bumps every entity's `date_updated`, which made incremental search sync re-copy every entity and
  made incremental resolution rescore everything.
- `name_group` / `entity_evidence`: `date_marked` -> `date_mentions_changed` (a mention it counts changed) and
  `date_computed` -> `date_updated` (the row was rewritten).
- `ix_name_group_name_trgm`: trigram index for finding the names a changed entity could match.

Revision ID: 0107_change_times
Revises: 0106_unnamed_person_null
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from cipher.datastores.postgres.tables.access import VISIBILITY, policy_sql
from cipher.datastores.postgres.tables.changes import (
    ENTITY_EVIDENCE_STALE_FUNCTIONS,
    NAME_GROUP_STALE_FUNCTIONS,
    touch_trigger_sql,
)

revision = "0107_change_times"
down_revision = "0106_unnamed_person_null"
branch_labels = None
depends_on = None

_RENAMES = {"date_marked": "date_mentions_changed", "date_computed": "date_updated"}


def upgrade() -> None:
    op.create_table(
        "entity_graph_metric",
        sa.Column("entity_id", sa.String, sa.ForeignKey("entity.id", ondelete="CASCADE"), nullable=False),
        sa.Column("dataset_id", sa.String, sa.ForeignKey("dataset.id", ondelete="CASCADE"), nullable=False),
        sa.Column("projection", sa.String, nullable=False),
        sa.Column("metrics", JSONB, nullable=False),
        sa.Column("date_created", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("date_updated", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("dataset_id", "projection", "entity_id", name="pk_entity_graph_metric"),
    )
    op.execute(
        """
        INSERT INTO entity_graph_metric (entity_id, dataset_id, projection, metrics)
        SELECT e.id, split_part(m.key, ':', 2), split_part(m.key, ':', 1), m.value
        FROM entity e, jsonb_each(e.graph_metrics) m
        WHERE EXISTS (SELECT 1 FROM dataset d WHERE d.id = split_part(m.key, ':', 2))
        """
    )
    op.create_index("ix_entity_graph_metric_entity", "entity_graph_metric", ["entity_id"])
    op.execute(
        "CREATE INDEX ix_entity_graph_metric_community ON entity_graph_metric "
        "(dataset_id, projection, (metrics->>'community'))"
    )
    op.execute(
        "CREATE INDEX ix_entity_graph_metric_pagerank ON entity_graph_metric "
        "(dataset_id, projection, ((metrics->>'pagerank')::float) DESC)"
    )
    op.create_index("ix_entity_graph_metric_date_updated", "entity_graph_metric", ["date_updated"])
    for statement in touch_trigger_sql("entity_graph_metric", "date_updated"):
        op.execute(statement)
    visible, check_insert = VISIBILITY["entity_graph_metric"]
    for statement in policy_sql("entity_graph_metric", visible, check_insert=check_insert):
        op.execute(statement)
    op.execute("DROP INDEX IF EXISTS ix_entity_graph_metrics_gin")
    op.drop_column("entity", "graph_metrics")

    for table in ("name_group", "entity_evidence"):
        for old, new in _RENAMES.items():
            op.alter_column(table, old, new_column_name=new)
    for statement in NAME_GROUP_STALE_FUNCTIONS + ENTITY_EVIDENCE_STALE_FUNCTIONS:
        op.execute(statement)
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_name_group_name_trgm ON name_group USING gin (normalized_value gin_trgm_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_name_group_name_trgm")
    for table in ("name_group", "entity_evidence"):
        for old, new in _RENAMES.items():
            op.alter_column(table, new, new_column_name=old)
    for statement in NAME_GROUP_STALE_FUNCTIONS + ENTITY_EVIDENCE_STALE_FUNCTIONS:
        op.execute(statement.replace("date_mentions_changed", "date_marked"))

    op.add_column("entity", sa.Column("graph_metrics", JSONB, nullable=False, server_default="{}"))
    op.execute(
        """
        UPDATE entity e SET graph_metrics = g.metrics
        FROM (
            SELECT entity_id, jsonb_object_agg(projection || ':' || dataset_id, metrics) AS metrics
            FROM entity_graph_metric GROUP BY entity_id
        ) g
        WHERE e.id = g.entity_id
        """
    )
    op.execute("CREATE INDEX ix_entity_graph_metrics_gin ON entity USING gin (graph_metrics)")
    op.drop_table("entity_graph_metric")
