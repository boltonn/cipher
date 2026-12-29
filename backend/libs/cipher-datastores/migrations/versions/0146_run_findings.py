"""`enrichment_run.findings`: what a step's dataset held of what it looks for, when it completed.

Null for runs from before this, and for steps that find nothing themselves.

Revision ID: 0146_run_findings
Revises: 0145_lookup_functions
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0146_run_findings"
down_revision: str | None = "0145_lookup_functions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.add_column("enrichment_run", sa.Column("findings", postgresql.JSONB(), nullable=True))


def downgrade() -> None:  # noqa: D103
    op.drop_column("enrichment_run", "findings")
