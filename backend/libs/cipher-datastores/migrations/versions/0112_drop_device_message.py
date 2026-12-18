"""Drop the unused `device` and Postgres `message` tables and `contact.device_id`.

Nothing wrote or read them (0 rows): `message` required a device and no step ever created one.
Phone messages in Elasticsearch keep their own `device_id` field.

Revision ID: 0112_drop_device_message
Revises: 0111_secure_content_tables
"""

import sqlalchemy as sa
from alembic import op

revision = "0112_drop_device_message"
down_revision = "0111_secure_content_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Drop `message`, `contact.device_id` and `device`."""
    # Tables first, with their policies (a database secured before `device` left `VISIBILITY` has a policy
    # on `device` reading `message` and `contact.device_id`); CASCADE also drops the contact foreign key.
    op.execute("DROP TABLE IF EXISTS message, device CASCADE")
    op.drop_column("contact", "device_id")


def downgrade() -> None:
    """Recreate `device` and `contact.device_id` (empty); `message` isn't restored."""
    op.create_table(
        "device",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("name", sa.String(), nullable=True, unique=True),
    )
    op.add_column(
        "contact",
        sa.Column("device_id", sa.String(), sa.ForeignKey("device.id", ondelete="SET NULL"), nullable=True),
    )
