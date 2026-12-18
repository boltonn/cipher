"""`location.dataset_ids` replaces `location.dataset_id`: a place can belong to several datasets.

An observation (a photo's GPS, a coordinate in a document) is in its file's dataset; a place (an address,
a gazetteer place, one an analyst made) is in every dataset its entity is in, kept in step by
`cipher_place_dataset_ids` on `entity`. Deleting a dataset removes it from the array and deletes what is
left in no dataset. No downgrade. Revision ID: 0117_location_dataset_ids. Revises: 0116_capture_deleted_rows.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

from cipher.datastores.postgres.tables.access import TRIGGER_FUNCTIONS, VISIBILITY, policy_sql

revision = "0117_location_dataset_ids"
down_revision = "0116_capture_deleted_rows"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add and backfill `dataset_ids`, drop `dataset_id`, refresh the location policy and triggers."""
    op.add_column(
        "location", sa.Column("dataset_ids", ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'"))
    )
    op.execute("UPDATE location SET dataset_ids = ARRAY[dataset_id::text] WHERE dataset_id IS NOT NULL")
    op.execute(
        "UPDATE location l SET dataset_ids = ARRAY(SELECT DISTINCT unnest(l.dataset_ids || e.dataset_ids)) "
        "FROM entity e WHERE e.location_id = l.id"
    )
    op.execute(
        "UPDATE location c SET dataset_ids = p.dataset_ids FROM location p "
        "WHERE c.parent_id = p.id AND c.dataset_ids = '{}'"
    )
    visible, check_insert = VISIBILITY["location"]
    for statement in policy_sql("location", visible, check_insert=check_insert):
        op.execute(statement)
    op.drop_column("location", "dataset_id")
    op.create_index("ix_location_dataset_ids", "location", ["dataset_ids"], postgresql_using="gin")
    for statement in TRIGGER_FUNCTIONS:
        op.execute(statement)
    op.execute(
        "CREATE OR REPLACE FUNCTION cipher_place_dataset_ids() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER "
        "SET search_path = public AS $$ BEGIN "
        "UPDATE location l SET dataset_ids = ARRAY(SELECT DISTINCT unnest(l.dataset_ids || NEW.dataset_ids)) "
        "WHERE l.id = NEW.location_id AND NOT l.dataset_ids @> NEW.dataset_ids; RETURN NULL; END $$"
    )
    op.execute(
        "CREATE TRIGGER cipher_place_dataset_ids AFTER INSERT OR UPDATE OF dataset_ids, location_id ON entity "
        "FOR EACH ROW WHEN (NEW.location_id IS NOT NULL) EXECUTE FUNCTION cipher_place_dataset_ids()"
    )


def downgrade() -> None:
    """No downgrade: the detach function and policies now read `dataset_ids`."""
    raise NotImplementedError("0117_location_dataset_ids has no downgrade")
