"""Relayed senders: header name mentions keep only the poster's name.

`"Jamie Keller via Tidewater Sports" <mailer@leagueapps.com>` used to become the name mention
"Jamie Keller via Tidewater Sports" paired with the service's address. Now it is "Jamie Keller" on
`header.from.relayed` (so it no longer pairs with that address) with no address context.
Same rule as `split_relayed_name`; relayed names that are themselves addresses are dropped.

Revision ID: 0064_relayed_sender_names
Revises: 0063_extractor_pyocr
Create Date: 2026-11-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from cipher.datastores.postgres.utils import normalize_name
from cipher.schemas.content.email import RELAYED_SUFFIX, split_relayed_name

revision: str = "0064_relayed_sender_names"
down_revision: str | None = "0063_extractor_pyocr"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Rewrite relayed header name mentions to the poster's name on `<field path>.relayed`."""
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT id, surface_text, context, field_path FROM mention "
            "WHERE extractor = 'email_headers' AND selector_type IS NULL AND entity_attribute = 'name' "
            "AND context IS NOT NULL AND field_path LIKE 'header.%' AND field_path NOT LIKE :relayed "
            "AND (surface_text ~* '\\svia\\s' OR surface_text ~ '\\)\\s*$')"
        ),
        {"relayed": f"%{RELAYED_SUFFIX}"},
    ).all()
    updates, drops = [], []
    for mention_id, surface, address, field_path in rows:
        relayed = split_relayed_name(surface, address=address)
        if not relayed:
            continue
        poster = relayed[0]
        if "@" in poster:
            drops.append(mention_id)
            continue
        updates.append(
            {
                "id": mention_id,
                "surface": poster,
                "normalized": normalize_name(poster),
                "field_path": f"{field_path}{RELAYED_SUFFIX}",
            }
        )
    if updates:
        conn.execute(
            sa.text(
                "UPDATE mention SET surface_text = :surface, normalized_value = :normalized, "
                "field_path = :field_path, context = NULL WHERE id = :id"
            ),
            updates,
        )
    if drops:
        conn.execute(sa.text("DELETE FROM mention WHERE id = ANY(:ids) AND entity_id IS NULL"), {"ids": drops})


def downgrade() -> None:
    """One-way data repair: the original display names are still in the email headers."""
