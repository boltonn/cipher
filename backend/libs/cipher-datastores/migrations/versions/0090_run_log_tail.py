"""enrichment_run.log_tail: the last lines a plan step printed, refreshed by its worker's heartbeat.

Revision ID: 0090_run_log_tail
Revises: 0089_person_birth_date_index
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0090_run_log_tail"
down_revision: str | None = "0089_person_birth_date_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("enrichment_run", sa.Column("log_tail", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("enrichment_run", "log_tail")
