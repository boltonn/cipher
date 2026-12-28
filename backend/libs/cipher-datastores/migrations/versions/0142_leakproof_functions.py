"""Non-admins look rows up by index: the functions behind email and name lookups are marked LEAKPROOF.

Row-level security keeps any other function's condition out of the index, so opening an email read the whole
`file` table (1.5 s on Enron, against 0.01 s for an admin). See docs/access-control.md.

Revision ID: 0142_leakproof_functions
Revises: 0141_file_dataset_filetype
Create Date: 2026-12-28
"""

from collections.abc import Sequence

from alembic import op

from cipher.datastores.postgres.tables.access import LEAKPROOF_FUNCTIONS, LEAKPROOF_SQL

revision: str = "0142_leakproof_functions"
down_revision: str | None = "0141_file_dataset_filetype"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.execute(LEAKPROOF_SQL)


def downgrade() -> None:  # noqa: D103
    for function in LEAKPROOF_FUNCTIONS:
        op.execute(f"ALTER FUNCTION {function} NOT LEAKPROOF")
