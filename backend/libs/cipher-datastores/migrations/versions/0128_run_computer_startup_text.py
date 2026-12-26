"""What an estimate needs to know about a run besides its duration.

`enrichment_run.computer`: the hardware it ran on. `startup_seconds`: from claiming a plan step until its work
began (loading models). `text_bytes`: how much text it read, for the steps whose time follows it.

Revision ID: 0128_run_computer_startup_text
Revises: 0127_emblem_look_alike_group
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0128_run_computer_startup_text"
down_revision: str | None = "0127_emblem_look_alike_group"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.add_column("enrichment_run", sa.Column("computer", sa.String(), nullable=True))
    op.add_column("enrichment_run", sa.Column("startup_seconds", sa.Float(), nullable=True))
    op.add_column("enrichment_run", sa.Column("text_bytes", sa.BigInteger(), nullable=True))


def downgrade() -> None:  # noqa: D103
    op.drop_column("enrichment_run", "text_bytes")
    op.drop_column("enrichment_run", "startup_seconds")
    op.drop_column("enrichment_run", "computer")
