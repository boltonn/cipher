"""Emblem matching counts emblems, not images.

Revision ID: 0147_emblem_unit
Revises: 0146_run_findings
Create Date: 2026-12-29
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0147_emblem_unit"
down_revision: str | None = "0146_run_findings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.execute("UPDATE enrichment_run SET unit = 'emblem' WHERE enrichment_type = 'emblem_matching' AND unit = 'image'")


def downgrade() -> None:  # noqa: D103
    op.execute("UPDATE enrichment_run SET unit = 'image' WHERE enrichment_type = 'emblem_matching' AND unit = 'emblem'")
