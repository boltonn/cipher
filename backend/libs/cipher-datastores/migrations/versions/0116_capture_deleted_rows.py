"""Capture deleted rows for the search read model: raw SQL, trigger and cascade deletes included.

A row trigger on every table an Elasticsearch index is built from records each deleted row's document key in a
temporary table when the transaction sets `cipher.capture_deletes`; the API's projecting sessions read it before
commit and delete those documents (`postgres/deletions.py`).
Revision ID: 0116_capture_deleted_rows. Revises: 0115_byte_summaries.
"""

from alembic import op

from cipher.datastores.postgres.deletions import CAPTURE_FUNCTIONS, CAPTURED_DELETES, capture_trigger_sql

revision = "0116_capture_deleted_rows"
down_revision = "0115_byte_summaries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the capture functions and a trigger on every indexed table."""
    for statement in CAPTURE_FUNCTIONS:
        op.execute(statement)
    for table, key in CAPTURED_DELETES.items():
        for statement in capture_trigger_sql(table, key):
            op.execute(statement)


def downgrade() -> None:
    """Drop the triggers and functions."""
    for table in CAPTURED_DELETES:
        op.execute(f'DROP TRIGGER IF EXISTS cipher_capture_deleted ON "{table}"')
    op.execute("DROP FUNCTION IF EXISTS cipher_take_deleted_rows()")
    op.execute("DROP FUNCTION IF EXISTS cipher_capture_deleted()")
