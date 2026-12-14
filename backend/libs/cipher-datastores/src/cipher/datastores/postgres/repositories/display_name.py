"""Re-pick person / organization display names from their spellings (`cipher.names.pick_display_name`).

Used after each resolution run and by every merge, so an entity's name depends on its evidence, not on
which spelling arrived first. A name an analyst set (`is_display_name_set`) or a verified entity's name
is never changed. The old name stays an alias.
"""

from collections import Counter

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories.entity_name_key import refresh_entity_name_keys
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.utils import normalize_name
from cipher.names import NameKind, pick_display_name, strip_copy_marker
from cipher.schemas.graph.mention import MentionedType
from cipher.schemas.graph.ontology import EntityType
from cipher.schemas.identity.person import UNNAMED_PERSON

_KINDS: dict[EntityType, NameKind] = {EntityType.PERSON: "person", EntityType.ORGANIZATION: "organization"}


def is_name_locked(entity: EntityTable) -> bool:
    """An analyst's name or a verified entity's name is kept as is."""
    return entity.is_display_name_set or entity.is_verified


async def name_spellings(session: AsyncSession, entity_ids: list[str]) -> dict[str, tuple[Counter, set[str]]]:
    """`entity_id -> (spelling -> name mentions, spellings from a structured field such as an email header)`."""
    rows = await session.execute(
        select(
            MentionTable.entity_id,
            MentionTable.surface_text,
            func.count(),
            func.bool_or(MentionTable.mentioned_type == MentionedType.STRUCTURED_FIELD),
        )
        .where(MentionTable.entity_id.in_(entity_ids), MentionTable.entity_attribute == "name")
        .group_by(MentionTable.entity_id, MentionTable.surface_text)
    )
    out: dict[str, tuple[Counter, set[str]]] = {}
    for entity_id, surface, count, structured in rows:
        counts, own = out.setdefault(entity_id, (Counter(), set()))
        counts[surface] += count
        if structured:
            own.add(surface)
    return out


def best_name(
    entity: EntityTable,
    counts: Counter,
    own: set[str],
    *,
    extra_names: tuple[str, ...] = (),
    same_key_only: bool,
) -> str:
    """The display name `entity` should have; `same_key_only` keeps it on its current name key."""
    names = Counter({name: 0 for name in [entity.display_name, *(entity.aliases or []), *extra_names]})
    names.update(counts)
    names.pop(UNNAMED_PERSON, None)
    if same_key_only:
        names = Counter({n: c for n, c in names.items() if normalize_name(n) == entity.display_name_normalized})
    try:
        return pick_display_name(names, kind=_KINDS.get(entity.entity_type, "other"), own_names=own)
    except ValueError:
        return entity.display_name


async def set_display_name(session: AsyncSession, entity: EntityTable, name: str, *, aliases: list[str]) -> None:
    """Rename `entity`, keeping every other spelling as an alias, and re-key it."""
    seen, kept = {name.casefold()}, []
    for alias in [*aliases, entity.display_name]:
        alias = strip_copy_marker(alias or "")  # `Greg Wexley(2` is not another name
        if alias and alias != UNNAMED_PERSON and alias.casefold() not in seen:
            seen.add(alias.casefold())
            kept.append(alias)
    await session.execute(
        update(EntityTable)
        .where(EntityTable.id == entity.id)
        .values(display_name=name, display_name_normalized=normalize_name(name), aliases=kept)
    )
    await refresh_entity_name_keys(
        session, entity_id=entity.id, entity_type=entity.entity_type, display_name=name, aliases=kept
    )


async def refresh_display_names(session: AsyncSession, *, dataset_id: str) -> int:
    """Re-pick every unlocked person / organization name in a dataset among spellings on its name key.

    Staying on the name key keeps resolution units stable (`DoorDash, Inc` never silently becomes
    `DoorDash`; that takes a merge). Does not commit. Returns how many names changed.
    """
    entities = (
        (
            await session.execute(
                select(EntityTable).where(
                    EntityTable.dataset_id == dataset_id,
                    EntityTable.entity_type.in_(list(_KINDS)),
                    EntityTable.is_display_name_set.is_(False),
                    EntityTable.is_verified.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    spellings = await name_spellings(session, [e.id for e in entities])
    changed = 0
    for entity in entities:
        counts, own = spellings.get(entity.id, (Counter(), set()))
        name = best_name(entity, counts, own, same_key_only=True)
        if name != entity.display_name:
            await set_display_name(session, entity, name, aliases=list(entity.aliases or []))
            changed += 1
    return changed
