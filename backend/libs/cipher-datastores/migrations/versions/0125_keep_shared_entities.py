"""Deleting a dataset keeps an entity other datasets' mentions or links still name, in those datasets.

`cipher_dataset_detach` deleted every entity left in no dataset, even one whose mentions or links were also in
another dataset (an entity created while resolving one dataset, over texts another dataset shares), unresolving
those mentions and dropping the links. It now gives such an entity the datasets of what still names it.

Revision ID: 0125_keep_shared_entities
Revises: 0124_text_mentions_checked_index
Create Date: 2026-12-21
"""

from collections.abc import Sequence

from alembic import op

from cipher.datastores.postgres.tables.access import TRIGGER_FUNCTIONS

revision: str = "0125_keep_shared_entities"
down_revision: str | None = "0124_text_mentions_checked_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    for statement in TRIGGER_FUNCTIONS:
        if "cipher_dataset_detach()" in statement:
            op.execute(statement)


def downgrade() -> None:
    """Keeps the corrected function: the old one lost shared evidence."""
