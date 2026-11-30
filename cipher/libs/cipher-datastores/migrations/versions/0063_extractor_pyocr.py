"""`extracted_text.extractor`: OCR rows written as `pyvllm` before OCR moved into pyocr are `pyocr`.

`Extractor.PYVLLM` became `Extractor.PYOCR` without migrating the rows, so those texts failed validation.

Revision ID: 0063_extractor_pyocr
Revises: 0062_entity_group
Create Date: 2026-11-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0063_extractor_pyocr"
down_revision: str | None = "0062_entity_group"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE extracted_text SET extractor = 'pyocr' WHERE extractor = 'pyvllm'")


def downgrade() -> None:
    """Nothing to undo: `pyvllm` is no longer a valid extractor."""
