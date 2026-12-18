"""Work units `text_file` and `contact_file` become `file`: they counted files like it and differed only in name.

`llm_file` stays: it keeps an LLM run's timings apart from a non-LLM run of the same step and scales
the estimate by the LLM concurrency.

Revision ID: 0113_file_work_units
Revises: 0112_drop_device_message
"""

from alembic import op

revision = "0113_file_work_units"
down_revision = "0112_drop_device_message"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Keep every recorded run's timings, under `file`."""
    op.execute("UPDATE enrichment_run SET unit = 'file' WHERE unit IN ('text_file', 'contact_file')")


def downgrade() -> None:
    """Nothing to undo: which runs were `text_file` or `contact_file` isn't kept."""
