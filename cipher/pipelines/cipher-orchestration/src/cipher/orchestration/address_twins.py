"""Merge auto-created people named on the same personal email address.

`Greg Wexley`, `Greg W` and `Gregory Wexley` all writing from `gwexley04@gmail.com` are one person.
An address owned by its writer is strong evidence of identity; with names that agree it settles the
question without an analyst. Two people whose given names differ on one address (a family mailbox)
are never merged, and neither is a bare surname owner of such an address. Verified entities are
only ever merged into, never merged away.
"""

from collections import defaultdict

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories._merge import fold_entity
from cipher.names import compare_names, fold, is_role_address, parse_name
from cipher.names.compare import Level

_OWNERS_SQL = """
SELECT s.id AS address_id, s.display_name AS address, o.id, o.display_name, o.is_verified, o.is_provisional,
       (SELECT count(*) FROM mention m WHERE m.entity_id = o.id) AS mentions
FROM entity_relationship r
JOIN entity s ON s.id = r.dst_entity_id
JOIN selector sel ON sel.entity_id = s.id AND sel.selector_type = 'EMAIL'
JOIN entity o ON o.id = r.src_entity_id AND o.entity_type = 'PERSON'
WHERE r.dataset_id = :ds AND r.relationship_type = 'HAS_SELECTOR'
"""


def same_person(a: str, b: str, *, surname_words: frozenset[str] = frozenset()) -> bool:
    """Names that can be one person: nothing differs and the surnames agree (`Greg W` ~ `Greg Wexley`)."""
    c = compare_names(a, b, surname_words=surname_words)
    return (
        c.level >= Level.MODERATE
        and c.components.get("given") != "differ"
        and c.components.get("surname") not in ("differ", "unknown")
    )


async def merge_address_twins(session: AsyncSession, dataset_id: str) -> int:
    """Fold auto-created people into the person they share a personal address with. Returns entities merged."""
    owners: dict[str, list] = defaultdict(list)
    for row in await session.execute(text(_OWNERS_SQL), {"ds": dataset_id}):
        if not is_role_address(row.address):
            owners[row.address_id].append(row)
    merged: dict[str, str] = {}
    for rows in owners.values():
        rows = [r for r in rows if r.id not in merged]
        if len(rows) < 2:
            continue
        surnames = frozenset(
            fold(parsed.primary_surname) for r in rows if (parsed := parse_name(r.display_name)).primary_surname
        )

        def same(a: str, b: str, surnames: frozenset[str] = surnames) -> bool:
            return same_person(a, b, surname_words=surnames)

        # given names that differ on one address: a shared mailbox, where a bare surname could be anyone
        shared = any(not same(x.display_name, y.display_name) for x in rows for y in rows if x is not y)
        keeper = min(rows, key=lambda r: (not r.is_verified, r.is_provisional, -r.mentions, r.display_name, r.id))
        for row in rows:
            if row is keeper or row.is_verified or not row.is_provisional:
                continue
            if shared and len(row.display_name.split()) == 1:
                continue
            others = [r for r in rows if r is not row]
            if same(row.display_name, keeper.display_name) and all(
                same(row.display_name, r.display_name) or same(r.display_name, keeper.display_name) for r in others
            ):
                await fold_entity(session, source_id=row.id, target_id=keeper.id)
                merged[row.id] = keeper.id
    await session.commit()
    return len(merged)
