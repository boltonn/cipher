"""Trigram name indexes for person and organization entities only.

Name resolution looks for candidates of a name's own type; on the one index over every entity, selectors
(most entities, mostly addresses) filled each scan.

Revision ID: 0130_entity_name_trgm_by_type
Revises: 0129_entity_type_set
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0130_entity_name_trgm_by_type"
down_revision: str | None = "0129_entity_type_set"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TYPES = ("PERSON", "ORGANIZATION")


def upgrade() -> None:  # noqa: D103
    with op.get_context().autocommit_block():
        for entity_type in _TYPES:
            op.execute(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_entity_name_trgm_{entity_type.lower()} "
                f"ON entity USING gin (display_name_normalized gin_trgm_ops) WHERE entity_type = '{entity_type}'"
            )


def downgrade() -> None:  # noqa: D103
    with op.get_context().autocommit_block():
        for entity_type in _TYPES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS ix_entity_name_trgm_{entity_type.lower()}")
