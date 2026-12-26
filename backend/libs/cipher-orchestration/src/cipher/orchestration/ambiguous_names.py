"""Ambiguous names: a name that could be several entities stays unresolved, its suggestions kept.

`Wexley` in a family's mail could be any of them; only the text around each mention can say which. So an
ambiguous name group leaves the Resolve queue (`name_group.is_ambiguous`), resolution leaves it alone, and its
suggestions stay, so a mention can be linked one at a time where its text makes it clear ("Short names in
context" does that for the ones an email settles).

- An analyst marks a name group ambiguous in Resolve, or an auto-created entity in Verify: the entity is
  taken apart (mentions back to unresolved) and its merge suggestions become suggestions for its names.
- Resolution does the same by itself for a one-word person name that two or more verified people could be
  (`short_name_refers_to`): an auto-created `Wexley` with merge suggestions to Greg and Tom Wexley… and an
  unresolved `Wexley` suggested for both. An analyst's decision (either way) is never changed.
"""

from collections import defaultdict

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories import PostgresEntityMatchRepository
from cipher.datastores.postgres.tables.entity_match import EntityMatchTable
from cipher.names import short_name_refers_to
from cipher.schemas._base.exceptions import EntityNotFoundError
from cipher.schemas.graph.entity_match import EntityMatchCreate, EntityMatchStatus
from cipher.schemas.graph.entity_resolution import ResolutionExplanation

_ENTITY_SQL = """
SELECT e.id, e.dataset_ids, e.display_name_normalized FROM entity e
WHERE e.id = :id AND e.is_provisional AND NOT e.is_verified
"""
_KEYS_SQL = """
SELECT DISTINCT normalized_value FROM mention
WHERE entity_id = :id AND entity_attribute = 'name' AND normalized_value IS NOT NULL
"""
# auto-created one-word people with merge suggestions to two or more verified people
_SHARED_WORD_ENTITIES_SQL = """
SELECT e.id, e.display_name_normalized AS word, array_agg(DISTINCT t.display_name) AS targets
FROM entity e
JOIN entity_match em ON em.provisional_entity_id = e.id AND em.status = 'PENDING'
JOIN entity t ON t.id = em.entity_id AND t.entity_type = 'PERSON' AND NOT t.is_provisional
WHERE e.dataset_ids @> ARRAY[CAST(:ds AS text)] AND e.entity_type = 'PERSON' AND e.is_provisional AND NOT e.is_verified
  AND NOT e.is_display_name_set AND position(' ' IN e.display_name_normalized) = 0
GROUP BY e.id, e.display_name_normalized
HAVING count(DISTINCT t.id) >= 2
"""
# unresolved one-word names with name-group suggestions to verified people
_GROUP_CANDIDATES_SQL = """
SELECT g.normalized_value AS word, g.is_ambiguous, array_agg(DISTINCT t.display_name) AS targets
FROM name_group g
LEFT JOIN entity_match em ON em.dataset_id = g.dataset_id AND em.normalized_value = g.normalized_value
  AND em.mention_id IS NULL AND em.status = 'PENDING'
LEFT JOIN entity t ON t.id = em.entity_id AND t.entity_type = 'PERSON' AND NOT t.is_provisional
WHERE g.dataset_id = :ds AND g.ambiguity_reviewed_by IS NULL AND position(' ' IN g.normalized_value) = 0
GROUP BY g.normalized_value, g.is_ambiguous
"""
_FLAG_SQL = """
INSERT INTO name_group AS g (dataset_id, normalized_value, is_ambiguous, ambiguity_reviewed_by, is_stale)
VALUES (:ds, :key, :ambiguous, :by, true)
ON CONFLICT (dataset_id, normalized_value) DO UPDATE
SET is_ambiguous = EXCLUDED.is_ambiguous, ambiguity_reviewed_by = EXCLUDED.ambiguity_reviewed_by,
    date_updated = now()
"""


def _is_ambiguous(word: str, targets: list[str]) -> bool:
    """A name word (no digits: `wexley213` is a handle) that two or more of these people could be."""
    if not word.isalpha() and not word.replace("'", "").replace("-", "").isalpha():
        return False
    return sum(short_name_refers_to(word, target) for target in targets if target) >= 2


async def _flag(session: AsyncSession, *, dataset_id: str, key: str, ambiguous: bool, by: str | None) -> None:
    await session.execute(text(_FLAG_SQL), {"ds": dataset_id, "key": key, "ambiguous": ambiguous, "by": by})


async def take_apart(session: AsyncSession, *, entity_id: str, reviewed_by: str | None) -> list[str]:
    """Take an auto-created entity apart as ambiguous: mentions back to unresolved, merge suggestions kept. Caller commits.

    Returns its name group keys, now marked ambiguous.

    Raises:
        EntityNotFoundError: no auto-created, unverified entity has this id.
    """
    entity = (await session.execute(text(_ENTITY_SQL), {"id": entity_id})).one_or_none()
    if entity is None:
        raise EntityNotFoundError("Auto-created entity", entity_id)
    keys = list((await session.execute(text(_KEYS_SQL), {"id": entity_id})).scalars()) or [
        entity.display_name_normalized
    ]
    suggestions = (
        (
            await session.execute(
                select(EntityMatchTable).where(
                    EntityMatchTable.provisional_entity_id == entity_id,
                    EntityMatchTable.status == EntityMatchStatus.PENDING,
                )
            )
        )
        .scalars()
        .all()
    )
    suggestions = [(s.entity_id, s.similarity_score, s.match_method, s.explanation) for s in suggestions]
    await session.execute(text("DELETE FROM entity WHERE id = :id"), {"id": entity_id})
    matches = PostgresEntityMatchRepository(session=session)
    for dataset_id in entity.dataset_ids:
        for key in keys:
            for target_id, score, method, explanation in suggestions:
                await matches.create_name_group_match(
                    EntityMatchCreate(
                        dataset_id=dataset_id,
                        entity_id=target_id,
                        normalized_value=key,
                        similarity_score=score,
                        match_method=method,
                        explanation=ResolutionExplanation.model_validate(explanation) if explanation else None,
                    )
                )
            await _flag(session, dataset_id=dataset_id, key=key, ambiguous=True, by=reviewed_by)
    return keys


async def take_apart_shared_words(session: AsyncSession, dataset_id: str) -> int:
    """Take apart auto-created one-word people that two or more verified people could be (`Wexley`)."""
    rows = (await session.execute(text(_SHARED_WORD_ENTITIES_SQL), {"ds": dataset_id})).all()
    taken = 0
    for row in rows:
        if _is_ambiguous(row.word, row.targets):
            await take_apart(session, entity_id=row.id, reviewed_by=None)
            await session.commit()
            taken += 1
    return taken


async def mark_ambiguous_names(session: AsyncSession, dataset_id: str) -> int:
    """Mark unresolved one-word names suggested for two or more verified people ambiguous; unmark the rest.

    Only names no analyst has decided. Returns how many are newly marked.
    """
    changes: dict[bool, list[str]] = defaultdict(list)
    for row in (await session.execute(text(_GROUP_CANDIDATES_SQL), {"ds": dataset_id})).all():
        ambiguous = _is_ambiguous(row.word, [t for t in row.targets if t])
        if ambiguous != row.is_ambiguous:
            changes[ambiguous].append(row.word)
    for ambiguous, keys in changes.items():
        for key in keys:
            await _flag(session, dataset_id=dataset_id, key=key, ambiguous=ambiguous, by=None)
    await session.commit()
    return len(changes[True])
