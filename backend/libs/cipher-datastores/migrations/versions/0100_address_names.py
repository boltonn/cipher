"""Drop `name` mentions that are only an email address, and the auto-created people/organizations they made.

A header whose display name is the address itself (`"ann@firm.com" <ann@firm.com>`) became an untyped name
in the Resolve queue (guessed an organization), and NER tagged whole addresses as people. An address is a
selector, never a name: `extract-selectors` and `nerd` no longer emit these. The name-group and evidence
triggers mark the affected rows stale for the next recount.

Revision ID: 0100_address_names
Revises: 0099_found_by_extractors
Create Date: 2026-12-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0100_address_names"
down_revision: str | None = "0099_found_by_extractors"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ADDRESS = r"""'^[<(\["'']?\s*(mailto:)?[^\s@<>()]+@[^\s@<>()]+\.[^\s@<>()]+\s*[>)\]"'']?$'"""


def upgrade() -> None:
    """Delete the address-only name mentions, then the auto-created actors left with no mention."""
    op.execute(
        f"""
        DELETE FROM mention
        WHERE entity_attribute = 'name' AND selector_type IS NULL
          AND entity_type IS DISTINCT FROM 'SELECTOR' AND surface_text ~* {_ADDRESS}
        """
    )
    op.execute(
        f"""
        DELETE FROM entity e
        WHERE e.entity_type IN ('PERSON', 'ORGANIZATION', 'LOCATION') AND e.is_provisional
          AND e.display_name ~* {_ADDRESS}
          AND NOT EXISTS (SELECT 1 FROM mention m WHERE m.entity_id = e.id)
        """
    )


def downgrade() -> None:
    """Nothing to restore: re-running `extract-selectors` / `extract-entities` on the old code would recreate them."""
