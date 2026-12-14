"""`entity_evidence`: each entity's mentions per dataset counted ahead of time, so entity lists (Verify, the
entities table) filter by and sort on mention counts in milliseconds at any size.

Statement triggers on `mention` mark touched (dataset, entity) rows stale; `refresh_entity_evidence` recounts
them (each resolution run, and a request for the few an analyst just changed). The upgrade counts every
existing entity once.

Revision ID: 0098_entity_evidence
Revises: 0097_sub_org_of_edge_only
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from cipher.datastores.postgres.tables.changes import ENTITY_EVIDENCE_STALE_FUNCTIONS, ENTITY_EVIDENCE_STALE_TRIGGERS
from cipher.schemas.graph.mention import HIDEABLE_SOURCE_TAGS

revision: str = "0098_entity_evidence"
down_revision: str | None = "0097_sub_org_of_edge_only"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the table and triggers, then count every (dataset, entity) once."""
    op.create_table(
        "entity_evidence",
        sa.Column("dataset_id", sa.String(), sa.ForeignKey("dataset.id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_id", sa.String(), sa.ForeignKey("entity.id", ondelete="CASCADE"), nullable=False),
        sa.Column("mention_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("file_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_correspondent", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("visible_mention_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("visible_file_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("visible_is_correspondent", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("is_stale", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("date_computed", sa.DateTime(timezone=True), nullable=True),
        sa.Column("date_marked", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("dataset_id", "entity_id", name="pk_entity_evidence"),
    )
    op.create_index("ix_entity_evidence_entity", "entity_evidence", ["entity_id"])
    op.create_index("ix_entity_evidence_stale", "entity_evidence", ["dataset_id"], postgresql_where=sa.text("is_stale"))
    op.create_index("ix_entity_evidence_mentions", "entity_evidence", ["dataset_id", sa.text("mention_count DESC")])
    op.create_index(
        "ix_entity_evidence_visible_mentions", "entity_evidence", ["dataset_id", sa.text("visible_mention_count DESC")]
    )
    op.execute("SET LOCAL lock_timeout = '15s'")
    for statement in [*ENTITY_EVIDENCE_STALE_FUNCTIONS, *ENTITY_EVIDENCE_STALE_TRIGGERS]:
        op.execute(statement)
    op.execute(
        sa.text(
            """INSERT INTO entity_evidence (
                   dataset_id, entity_id, mention_count, file_count, is_correspondent,
                   visible_mention_count, visible_file_count, visible_is_correspondent, is_stale, date_computed)
               SELECT m.dataset_id, m.entity_id, count(*), count(DISTINCT m.file_id),
                   coalesce(bool_or(m.field_path LIKE 'header.%'), false),
                   count(*) FILTER (WHERE v.v), count(DISTINCT m.file_id) FILTER (WHERE v.v),
                   coalesce(bool_or(m.field_path LIKE 'header.%') FILTER (WHERE v.v), false), false, now()
               FROM mention m JOIN entity e ON e.id = m.entity_id LEFT JOIN file f ON f.id = m.file_id,
                   LATERAL (SELECT NOT coalesce(f.source_tags ?| CAST(:hideable AS text[]), false) AS v) v
               WHERE m.entity_id IS NOT NULL AND m.dataset_id IS NOT NULL
               GROUP BY m.dataset_id, m.entity_id"""
        ).bindparams(hideable=list(HIDEABLE_SOURCE_TAGS))
    )


def downgrade() -> None:
    """Drop the triggers, functions and table."""
    for trigger in ("insert", "update", "delete"):
        op.execute(f"DROP TRIGGER IF EXISTS cipher_entity_evidence_{trigger} ON mention")
    op.execute("DROP FUNCTION IF EXISTS cipher_entity_evidence_stale()")
    op.execute("DROP FUNCTION IF EXISTS cipher_entity_evidence_mark(jsonb)")
    op.drop_table("entity_evidence")
