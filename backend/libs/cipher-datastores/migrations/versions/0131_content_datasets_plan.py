"""`cipher_content_datasets` runs on generic plans (plans made for each call's arrays were ~25x slower).

Revision ID: 0131_content_datasets_plan
Revises: 0130_entity_name_trgm_by_type
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0131_content_datasets_plan"
down_revision: str | None = "0130_entity_name_trgm_by_type"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.execute("ALTER FUNCTION cipher_content_datasets(text[], text[]) SET plan_cache_mode = force_generic_plan")


def downgrade() -> None:  # noqa: D103
    op.execute("ALTER FUNCTION cipher_content_datasets(text[], text[]) RESET plan_cache_mode")
