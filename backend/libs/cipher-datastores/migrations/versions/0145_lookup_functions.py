"""Non-admins' email, file name and entity name lookups run by function, so they're fast without a superuser (RDS).

Revision ID: 0145_lookup_functions
Revises: 0144_large_entity_pages
Create Date: 2026-12-28
"""

from collections.abc import Sequence

from alembic import op

from cipher.datastores.postgres.tables.access import LOOKUP_FUNCTIONS

revision: str = "0145_lookup_functions"
down_revision: str | None = "0144_large_entity_pages"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    for function in LOOKUP_FUNCTIONS:
        op.execute(function)


def downgrade() -> None:  # noqa: D103
    op.execute("DROP FUNCTION IF EXISTS cipher_selector_counts(text[])")
    op.execute("DROP FUNCTION IF EXISTS cipher_find_files(text, text)")
    op.execute("DROP FUNCTION IF EXISTS cipher_find_entities(text, text, double precision)")
