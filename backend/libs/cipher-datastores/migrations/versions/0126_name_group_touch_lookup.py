"""Deleting mentions no longer scans every unresolved mention of the dataset per name.

`cipher_touch_name_group` looked up one remaining mention per name with `dataset_ids @> ARRAY[...]`. Its cached
plan used the GIN index on `dataset_ids`, which matches every unresolved mention of the dataset: about 140 ms a name
on Enron. It now filters on the name and checks the dataset with `= ANY`.

Revision ID: 0126_name_group_touch_lookup
Revises: 0125_keep_shared_entities
Create Date: 2026-12-21
"""

from collections.abc import Sequence

from alembic import op

from cipher.datastores.postgres.tables.changes import TOUCH_NAME_GROUP_FUNCTION

revision: str = "0126_name_group_touch_lookup"
down_revision: str | None = "0125_keep_shared_entities"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.execute(TOUCH_NAME_GROUP_FUNCTION)


def downgrade() -> None:
    """Keeps the faster function: it finds the same rows."""
