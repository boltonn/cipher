"""Language detection and translation runs record device `na`, like every other fixed-device step.

They recorded `cpu` and `cuda`/`api`, which the estimator (expecting `na`) never matched, so their
history was ignored. Revision ID: 0114_fixed_device_runs. Revises: 0113_file_work_units.
"""

from alembic import op

revision = "0114_fixed_device_runs"
down_revision = "0113_file_work_units"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Relabel their recorded runs so the estimator uses them."""
    op.execute(
        "UPDATE enrichment_run SET device = 'na' "
        "WHERE enrichment_type IN ('language_detection', 'translation') AND device <> 'na'"
    )


def downgrade() -> None:
    """Nothing to undo: the original device labels aren't kept."""
