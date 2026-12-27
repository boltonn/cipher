"""`enrichment.dataset_id`: a file's dataset on its enrichment rows, so progress counts skip the file join.

Counting Enron's 3.6 million enrichment rows by step and status joined every file: 3.5 s on the dataset page.
With the dataset on the row and (dataset_id, enrichment_type, status) indexed it is an index-only scan, 0.5 s.
A BEFORE INSERT trigger fills it from the file, so the code that queues steps is unchanged.

Revision ID: 0133_enrichment_dataset_id
Revises: 0132_profile_search_facets
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from cipher.datastores.postgres.tables.changes import ENRICHMENT_DATASET_FUNCTION, ENRICHMENT_DATASET_TRIGGER

revision: str = "0133_enrichment_dataset_id"
down_revision: str | None = "0132_profile_search_facets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:  # noqa: D103
    op.add_column("enrichment", sa.Column("dataset_id", sa.String(), nullable=True))
    op.execute(ENRICHMENT_DATASET_FUNCTION)
    op.execute(ENRICHMENT_DATASET_TRIGGER)
    op.execute(
        "UPDATE enrichment e SET dataset_id = f.dataset_id FROM file f "
        "WHERE e.enrichable_type = 'FILE' AND f.id = e.enrichable_id"
    )
    op.create_index("ix_enrichment_dataset_progress", "enrichment", ["dataset_id", "enrichment_type", "status"])


def downgrade() -> None:  # noqa: D103
    op.drop_index("ix_enrichment_dataset_progress", table_name="enrichment")
    op.execute("DROP TRIGGER IF EXISTS cipher_enrichment_dataset ON enrichment")
    op.execute("DROP FUNCTION IF EXISTS cipher_enrichment_dataset()")
    op.drop_column("enrichment", "dataset_id")
