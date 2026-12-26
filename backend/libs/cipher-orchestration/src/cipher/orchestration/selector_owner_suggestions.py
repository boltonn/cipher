"""Suggest who owns an unowned address from who it talks to (docs/entities.md §4).

An address nobody owns yet that emails (and is copied with) mostly the same people as one
person's known addresses is probably theirs. For every unowned email selector with enough
contacts, compare its contacts (rolled up to their owners) with each person's contacts -- rare contacts weigh more,
and a person whose address ever shared an email with the candidate is ruled out (one person's
two addresses are almost never on the same email; co-recipients are), and so is one whose name
the address contradicts (`cavanaugh.brandon@` or a header name sharing no word with it) -- and propose
`has_selector` person -> address when one person clearly stands out. Proposals land in
`entity_relationship_candidate` (method `shared_contacts`) for review on the entity page; nothing
is linked automatically. Part of `graph-analytics`; each run replaces its own pending proposals.
"""

import math
import re
from collections import Counter, defaultdict

from loguru import logger
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories.entity_relationship_candidate import (
    PostgresRelationshipCandidateRepository,
)
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_relationship_candidate import EntityRelationshipCandidateTable
from cipher.datastores.postgres.utils import any_of
from cipher.names import is_role_address
from cipher.schemas._base.review import ReviewStatus
from cipher.schemas.graph.entity_relationship import RelationshipCandidateCreate, RelationshipCandidateMethod
from cipher.schemas.graph.ontology import EntityType, RelationshipType, SelectorType

MIN_CONTACTS = 3
MIN_SHARED = 3
MIN_OVERLAP = 0.5
"""Share of the address's contacts the person must also talk to."""
MIN_LEAD = 1.5
"""The best person's overlap must beat the runner-up by this factor."""

_EDGES_SQL = text(
    """
    SELECT src_entity_id, dst_entity_id FROM entity_relationship
    WHERE dataset_ids @> ARRAY[CAST(:dataset_id AS text)] AND relationship_type = :emailed
    """
)
# Addresses that appeared together in one email's headers: two addresses of one person almost
# never do, so a person whose address shares an email with the candidate is someone else.
_SAME_EMAIL_SQL = text(
    """
    SELECT DISTINCT a.entity_id, b.entity_id
    FROM mention a JOIN mention b ON b.mentioned_id = a.mentioned_id AND b.entity_id <> a.entity_id
    WHERE a.dataset_ids @> ARRAY[CAST(:dataset_id AS text)] AND a.entity_id = ANY(:candidates)
      AND a.field_path LIKE 'header.%' AND b.field_path LIKE 'header.%'
      AND a.selector_type = :email AND b.selector_type = :email
    """
)

# The display names written next to each candidate address in headers.
_HEADER_NAMES_SQL = text(
    """
    SELECT DISTINCT entity_id, context FROM mention
    WHERE dataset_ids @> ARRAY[CAST(:dataset_id AS text)] AND entity_id = ANY(:candidates)
      AND selector_type = :email AND field_path LIKE 'header.%' AND context IS NOT NULL
    """
)

_NAME_TOKEN = re.compile(r"[^\W\d_]{3,}")


def _tokens(text_: str) -> set[str]:
    return {t.lower() for t in _NAME_TOKEN.findall(text_)}


def _names_conflict(*, address: str, header_names: set[str], person_names: set[str]) -> bool:
    """The address names someone (header name, or a `first.last` local part) who isn't this person."""
    person = set().union(*(_tokens(n) for n in person_names)) if person_names else set()
    local_part = _tokens(address.partition("@")[0].replace(".", " ").replace("_", " "))
    named = [_tokens(n) for n in header_names if _tokens(n)]
    if len(local_part) >= 2:
        named.append(local_part)
    return bool(named) and not any(tokens & person for tokens in named)


_OWNERS_SQL = text(
    """
    SELECT r.dst_entity_id, r.src_entity_id, e.entity_type
    FROM entity_relationship r JOIN entity e ON e.id = r.src_entity_id
    WHERE r.relationship_type = :has_selector AND r.dst_entity_id = ANY(:selectors)
    """
)


async def suggest_selector_owners(session: AsyncSession, *, dataset_id: str) -> dict[str, int]:
    """Propose owners for unowned addresses by shared contacts, replacing the last run's pending ones. Returns counts."""
    unowned, proposals = await propose_selector_owners(session, dataset_id=dataset_id)
    await session.execute(
        delete(EntityRelationshipCandidateTable).where(
            EntityRelationshipCandidateTable.dataset_id == dataset_id,
            EntityRelationshipCandidateTable.method == RelationshipCandidateMethod.SHARED_CONTACTS,
            EntityRelationshipCandidateTable.status == ReviewStatus.PENDING,
        )
    )
    await session.commit()
    await PostgresRelationshipCandidateRepository(session=session).create_batch(proposals)
    await session.commit()
    logger.info(f"Shared contacts: {unowned} unowned addresses, {len(proposals)} owner suggestions")
    return {"candidates": unowned, "proposed": len(proposals)}


async def propose_selector_owners(
    session: AsyncSession, *, dataset_id: str, pretend_unowned: frozenset[str] = frozenset()
) -> tuple[int, list[RelationshipCandidateCreate]]:
    """The proposals, without writing them. `pretend_unowned` hides those addresses' owners (for evaluation)."""
    contacts: dict[str, set[str]] = defaultdict(set)
    for src, dst in (
        await session.execute(_EDGES_SQL, {"dataset_id": dataset_id, "emailed": RelationshipType.EMAILED.name})
    ).all():
        if src != dst:
            contacts[src].add(dst)
            contacts[dst].add(src)
    if not contacts:
        return 0, []

    owner_rows = (
        await session.execute(
            _OWNERS_SQL, {"has_selector": RelationshipType.HAS_SELECTOR.name, "selectors": list(contacts)}
        )
    ).all()
    owners_of: dict[str, set[str]] = defaultdict(set)
    person_of: dict[str, str] = {}
    for selector_id, owner_id, owner_type in owner_rows:
        if selector_id in pretend_unowned:
            continue
        owners_of[selector_id].add(owner_id)
        if owner_type == EntityType.PERSON.name:
            person_of[selector_id] = owner_id
    sole_owner = {s: next(iter(o)) for s, o in owners_of.items() if len(o) == 1}
    as_actor = lambda node: sole_owner.get(node, node)  # noqa: E731

    person_contacts: dict[str, set[str]] = defaultdict(set)
    for selector_id, person_id in person_of.items():
        if sole_owner.get(selector_id) == person_id:
            person_contacts[person_id] |= {as_actor(c) for c in contacts[selector_id]} - {person_id}
    who_knows: dict[str, set[str]] = defaultdict(set)
    for person_id, known in person_contacts.items():
        for contact in known:
            who_knows[contact].add(person_id)

    rows = await session.execute(
        select(EntityTable.id, EntityTable.display_name).where(any_of(EntityTable.id, contacts))
    )
    names = {entity_id: display_name for entity_id, display_name in rows.all()}
    unowned = [s for s in contacts if s not in owners_of and "@" in names.get(s, "") and not is_role_address(names[s])]

    unowned = [s for s in unowned if len({as_actor(c) for c in contacts[s]}) >= MIN_CONTACTS]
    same_email: dict[str, set[str]] = defaultdict(set)
    for candidate, other in (
        await session.execute(
            _SAME_EMAIL_SQL,
            {"dataset_id": dataset_id, "candidates": unowned, "email": SelectorType.EMAIL.name},
        )
    ).all():
        same_email[candidate].add(as_actor(other))

    header_names: dict[str, set[str]] = defaultdict(set)
    for candidate, name in (
        await session.execute(
            _HEADER_NAMES_SQL,
            {"dataset_id": dataset_id, "candidates": unowned, "email": SelectorType.EMAIL.name},
        )
    ).all():
        header_names[candidate].add(name)

    # rare contacts say more: a newsletter or the mailbox owner talks to everyone
    degree = Counter({actor: len(known) for actor, known in who_knows.items()})
    rarity = lambda contact: 1 / math.log(2 + degree[contact])  # noqa: E731

    person_names: dict[str, set[str]] = defaultdict(set)
    for person_id, display_name, aliases in (
        await session.execute(
            select(EntityTable.id, EntityTable.display_name, EntityTable.aliases).where(
                any_of(EntityTable.id, person_contacts)
            )
        )
    ).all():
        person_names[person_id] = {display_name, *(aliases or [])}

    proposals: list[RelationshipCandidateCreate] = []
    for selector_id in unowned:
        mine = {as_actor(c) for c in contacts[selector_id]}
        excluded = mine | same_email[selector_id]
        weights: defaultdict[str, float] = defaultdict(float)
        counts: Counter[str] = Counter()
        for contact in mine:
            for p in who_knows.get(contact, ()):
                if p not in excluded:
                    weights[p] += rarity(contact)
                    counts[p] += 1
        ranked = sorted(weights.items(), key=lambda item: item[1], reverse=True)[:2]
        if not ranked:
            continue
        person_id, score = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
        overlap = counts[person_id]
        share = score / sum(rarity(c) for c in mine)
        if overlap < MIN_SHARED or share < MIN_OVERLAP or (runner_up and score < MIN_LEAD * runner_up):
            continue
        if _names_conflict(
            address=names[selector_id],
            header_names=header_names[selector_id],
            person_names=person_names.get(person_id, set()),
        ):
            continue
        proposals.append(
            RelationshipCandidateCreate(
                dataset_id=dataset_id,
                src_entity_id=person_id,
                dst_entity_id=selector_id,
                relationship_type=RelationshipType.HAS_SELECTOR,
                confidence=round(min(share, 0.95), 3),
                method=RelationshipCandidateMethod.SHARED_CONTACTS,
                explanation={
                    "reason": f"{overlap} of its {len(mine)} contacts are also theirs",
                    "shared_contacts": overlap,
                    "contacts": len(mine),
                    "weighted_share": round(share, 3),
                    "runner_up_score": round(runner_up, 3),
                },
            )
        )

    return len(unowned), proposals
