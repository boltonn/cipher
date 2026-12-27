"""`dataset_profile.search_facets`: the search page's filter counts, precounted by `cipher profile-dataset`.

Revision ID: 0132_profile_search_facets
Revises: 0131_content_datasets_plan
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0132_profile_search_facets"
down_revision: str | None = "0131_content_datasets_plan"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.add_column("dataset_profile", sa.Column("search_facets", JSONB(), nullable=True))


def downgrade() -> None:  # noqa: D103
    op.drop_column("dataset_profile", "search_facets")
