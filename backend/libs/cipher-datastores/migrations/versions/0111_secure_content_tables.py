"""Row-level security on the remaining tables holding content from the data.

Precounts (name_group, entity_evidence, dataset_profile) and table mappings follow their dataset; contacts
their file; comments what they're on.

Revision ID: 0111_secure_content_tables
Revises: 0110_restricted_events_rels
"""

from alembic import op

from cipher.datastores.postgres.tables.access import VISIBILITY, policy_sql

revision = "0111_secure_content_tables"
down_revision = "0110_restricted_events_rels"
branch_labels = None
depends_on = None

TABLES = (
    "name_group",
    "entity_evidence",
    "dataset_profile",
    "table_mapping",
    "contact",
    "comment",
)


def upgrade() -> None:
    """Enable row-level security and the read/insert/update/delete policies on each table."""
    for table in TABLES:
        visible, check_insert = VISIBILITY[table]
        for statement in policy_sql(table, visible, check_insert=check_insert):
            op.execute(statement)


def downgrade() -> None:
    """Drop the policies and turn row-level security off again."""
    for table in TABLES:
        for name in ("cipher_read", "cipher_insert", "cipher_update", "cipher_delete"):
            op.execute(f'DROP POLICY IF EXISTS {name} ON "{table}"')
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')
