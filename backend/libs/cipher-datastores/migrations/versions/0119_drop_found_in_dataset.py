"""Entities, relationships and events drop `dataset_id`: `dataset_ids` alone says which datasets they are in.

The found-in dataset is folded into `dataset_ids` first, so no row loses a dataset. A row left in no dataset is
deleted (in the dev data, one analyst-made person with no mentions or edges), as deleting a dataset now does.
The `cipher_seed_dataset_ids` triggers that copied `dataset_id` into `dataset_ids` on entity and event go; a
relationship created without datasets still gets the ones both its ends share.
No downgrade. Revision ID: 0119_drop_found_in_dataset. Revises: 0118_shared_selectors_groups.
"""

from alembic import op

from cipher.datastores.postgres.tables.access import TRIGGER_FUNCTIONS, TRIGGER_SQL

revision = "0119_drop_found_in_dataset"
down_revision = "0118_shared_selectors_groups"
branch_labels = None
depends_on = None

_TABLES = ("entity", "entity_relationship", "event")


def upgrade() -> None:  # noqa: D103
    for table in _TABLES:
        op.execute(f'DROP TRIGGER IF EXISTS cipher_seed_dataset_ids ON "{table}"')
        op.execute(
            f"UPDATE {table} SET dataset_ids = ARRAY(SELECT DISTINCT unnest(dataset_ids || ARRAY[dataset_id::text])) "
            "WHERE dataset_id IS NOT NULL AND NOT dataset_ids @> ARRAY[dataset_id::text]"
        )
    for table in _TABLES:
        op.execute(f"DELETE FROM {table} WHERE dataset_ids = '{{}}'")
        op.execute(f"ALTER TABLE {table} DROP COLUMN dataset_id")
    op.execute("DROP FUNCTION IF EXISTS cipher_seed_dataset_ids()")
    for statement in TRIGGER_FUNCTIONS:
        op.execute(statement)
    for statement in TRIGGER_SQL[("entity_relationship", "cipher_seed_dataset_ids")]:
        op.execute(statement)


def downgrade() -> None:
    """Not reversible: which dataset a row was first found in isn't kept."""
    raise NotImplementedError("0119_drop_found_in_dataset has no downgrade")
