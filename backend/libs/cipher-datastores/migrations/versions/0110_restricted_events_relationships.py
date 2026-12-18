"""Restricted evidence also counts events and relationships held only by datasets the reader can't see.

Revision ID: 0110_restricted_events_rels
Revises: 0109_file_filetype_index
"""

from alembic import op

from cipher.datastores.postgres.tables.access import RESTRICTED_EVIDENCE_FUNCTION

revision = "0110_restricted_events_rels"
down_revision = "0109_file_filetype_index"
branch_labels = None
depends_on = None

_PREVIOUS = """
CREATE OR REPLACE FUNCTION cipher_restricted_evidence(target text, readable text[])
RETURNS TABLE (kind text, evidence_count integer, dataset_ids text[], dataset_names text[], hidden_dataset_count integer)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    WITH hidden AS (
        SELECT 'mention' AS kind, m.dataset_ids FROM mention m
        WHERE m.entity_id = target AND NOT m.dataset_ids && readable
        UNION ALL
        SELECT 'face', f.dataset_ids FROM face f
        WHERE f.person_id = (SELECT e.person_id FROM entity e WHERE e.id = target) AND f.date_rejected IS NULL
          AND NOT f.dataset_ids && readable
        UNION ALL
        SELECT 'identity_document', d.dataset_ids FROM identity_document d
        WHERE d.person_id = target AND NOT d.dataset_ids && readable
    ), granting AS (
        SELECT DISTINCT h.kind, x.id, x.name, x.is_discoverable
        FROM hidden h CROSS JOIN LATERAL unnest(h.dataset_ids) g JOIN dataset x ON x.id = g
    )
    SELECT h.kind, count(*)::integer,
           coalesce((SELECT array_agg(g.id ORDER BY g.name) FROM granting g WHERE g.kind = h.kind AND g.is_discoverable), '{}'),
           coalesce((SELECT array_agg(g.name ORDER BY g.name) FROM granting g WHERE g.kind = h.kind AND g.is_discoverable), '{}'),
           (SELECT count(*)::integer FROM granting g WHERE g.kind = h.kind AND NOT g.is_discoverable)
    FROM hidden h GROUP BY h.kind
$$
"""


def upgrade() -> None:
    op.execute(RESTRICTED_EVIDENCE_FUNCTION)


def downgrade() -> None:
    op.execute(_PREVIOUS)
