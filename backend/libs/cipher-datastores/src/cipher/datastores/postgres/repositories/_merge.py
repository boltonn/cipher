"""The one merge: fold an entity into another, whatever its type.

`fold_entity` moves every row keyed on the entity id onto the survivor (dropping rows that would
self-reference or duplicate one it already has), then runs the type's own step: a person's faces,
face matches, date of birth and sex. Analyst merges, resolution and rekeying all go through it.
"""

from collections import Counter
from datetime import date, time
from enum import Enum

from sqlalchemy import and_, delete, literal, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories.display_name import best_name, is_name_locked, name_spellings
from cipher.datastores.postgres.repositories.emblem import PostgresEmblemRepository
from cipher.datastores.postgres.repositories.entity_name_key import refresh_entity_name_keys
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.tables.comment import CommentTable
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_match import EntityMatchTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.entity_relationship_candidate import EntityRelationshipCandidateTable
from cipher.datastores.postgres.tables.event_participant import EventParticipantTable
from cipher.datastores.postgres.tables.face import FaceTable
from cipher.datastores.postgres.tables.face_match import FaceMatchTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.tables.person import PersonTable
from cipher.datastores.postgres.utils import affected_rows, normalize_name
from cipher.schemas._base.exceptions import MergeConflictError
from cipher.schemas.graph.entity_match import EntityMatchStatus
from cipher.schemas.graph.ontology import EntityType
from cipher.schemas.interaction.comment import CommentableType
from cipher.schemas.interaction.tag import TagTargetType


async def _repoint_edge_table(session: AsyncSession, table, *, source_id: str, target_id: str) -> int:
    """Repoint a ``(src_entity_id, dst_entity_id, relationship_type)`` edge table.

    Moves rows off ``source_id`` onto ``target_id``, dropping self-loops and rows
    that would duplicate an edge ``target_id`` already has. Returns rows moved.
    """
    tbl = table.__table__
    await session.execute(
        delete(table).where(
            or_(
                and_(table.src_entity_id == source_id, table.dst_entity_id == target_id),
                and_(table.src_entity_id == target_id, table.dst_entity_id == source_id),
            )
        )
    )
    for own_col, other_col in (("src_entity_id", "dst_entity_id"), ("dst_entity_id", "src_entity_id")):
        existing = tbl.alias(f"existing_{own_col}")
        await session.execute(
            delete(table).where(
                getattr(table, own_col) == source_id,
                select(literal(1))
                .select_from(existing)
                .where(
                    existing.c[own_col] == target_id,
                    existing.c[other_col] == getattr(table, other_col),
                    existing.c.relationship_type == table.relationship_type,
                )
                .exists(),
            )
        )
    moved = 0
    for col in ("src_entity_id", "dst_entity_id"):
        moved += affected_rows(
            await session.execute(update(table).where(getattr(table, col) == source_id).values({col: target_id}))
        )
    return moved


async def repoint_entity_references(session: AsyncSession, *, source_id: str, target_id: str) -> dict[str, int]:
    """Repoint every row keyed on an entity id from ``source_id`` onto ``target_id``.

    Covers ``mention``, ``entity_relationship``, ``entity_relationship_candidate``,
    ``entity_match``, ``event_participant`` and ``comment`` (person + entity
    threads). Does **not** touch the ``entity`` row itself or the person-only
    tables (``face``, ``face_match``) -- `fold_entity` owns those and the final
    delete. Runs inside the caller's transaction; does not commit. Returns
    per-table repointed counts.
    """
    mentions = affected_rows(
        await session.execute(
            update(MentionTable).where(MentionTable.entity_id == source_id).values(entity_id=target_id)
        )
    )

    relationships = await _repoint_edge_table(
        session, EntityRelationshipTable, source_id=source_id, target_id=target_id
    )
    relationship_candidates = await _repoint_edge_table(
        session, EntityRelationshipCandidateTable, source_id=source_id, target_id=target_id
    )

    entity_matches = await _repoint_entity_matches(session, source_id=source_id, target_id=target_id)

    # event_participant: no uniqueness constraint, but avoid listing the survivor
    # on the same event twice.
    await session.execute(
        delete(EventParticipantTable).where(
            EventParticipantTable.entity_id == source_id,
            EventParticipantTable.event_id.in_(
                select(EventParticipantTable.event_id).where(EventParticipantTable.entity_id == target_id)
            ),
        )
    )
    event_participants = affected_rows(
        await session.execute(
            update(EventParticipantTable)
            .where(EventParticipantTable.entity_id == source_id)
            .values(entity_id=target_id)
        )
    )

    comments = affected_rows(
        await session.execute(
            update(CommentTable)
            .where(
                CommentTable.commentable_id == source_id,
                CommentTable.commentable_type == CommentableType.ENTITY,
            )
            .values(commentable_id=target_id)
        )
    )

    return {
        "mentions": mentions,
        "relationships": relationships,
        "relationship_candidates": relationship_candidates,
        "entity_matches": entity_matches,
        "event_participants": event_participants,
        "comments": comments,
        "tags": await _repoint_tags(session, source_id=source_id, target_id=target_id),
    }


async def _repoint_tags(session: AsyncSession, *, source_id: str, target_id: str) -> int:
    """Move the source's tag assignments onto the target and rebuild its tag columns."""
    tags = PostgresTagRepository(session)
    moved = len(await tags.list_for_target(target_type=TagTargetType.ENTITY, target_id=source_id))
    await tags.retarget(target_type=TagTargetType.ENTITY, source_id=source_id, target_id=target_id)
    return moved


def _collides(existing, *, column: str, target_id: str, key_cols: tuple[str, ...], extra: tuple = ()):
    """`EXISTS` a row on ``target_id`` sharing ``key_cols`` with the outer entity_match row."""
    return (
        select(literal(1))
        .select_from(existing)
        .where(
            existing.c[column] == target_id,
            *[existing.c[k] == getattr(EntityMatchTable, k) for k in key_cols],
            *extra,
        )
        .exists()
    )


async def _repoint_entity_matches(session: AsyncSession, *, source_id: str, target_id: str) -> int:
    """Repoint `entity_match` rows, dropping ones that would break its three unique keys.

    Keys: ``(mention_id, entity_id)``; the name-group ``(dataset_id, normalized_value,
    entity_id)``; the merge ``(dataset_id, provisional_entity_id, entity_id)``. On a
    name-group collision a decided source row wins over a pending target row, so a
    confirmed group stays confirmed on the survivor. A merge proposal left pointing
    the survivor at itself is dropped (pending) or un-flagged (decided, kept as audit).
    """
    t = EntityMatchTable
    existing = t.__table__.alias("existing")
    source_side = t.__table__.alias("source_side")
    is_group = and_(t.mention_id.is_(None), t.normalized_value.is_not(None))

    await session.execute(
        delete(t).where(
            t.entity_id == target_id,
            is_group,
            t.status == EntityMatchStatus.PENDING,
            _collides(
                source_side,
                column="entity_id",
                target_id=source_id,
                key_cols=("dataset_id", "normalized_value"),
                extra=(source_side.c.mention_id.is_(None), source_side.c.status != EntityMatchStatus.PENDING),
            ),
        )
    )
    for key_cols, scope in (
        (("mention_id",), t.mention_id.is_not(None)),
        (("dataset_id", "normalized_value"), is_group),
        (("dataset_id", "provisional_entity_id"), t.provisional_entity_id.is_not(None)),
    ):
        await session.execute(
            delete(t).where(
                t.entity_id == source_id,
                scope,
                _collides(existing, column="entity_id", target_id=target_id, key_cols=key_cols),
            )
        )
    moved = affected_rows(await session.execute(update(t).where(t.entity_id == source_id).values(entity_id=target_id)))

    await session.execute(
        delete(t).where(
            t.provisional_entity_id == source_id,
            _collides(
                existing, column="provisional_entity_id", target_id=target_id, key_cols=("dataset_id", "entity_id")
            ),
        )
    )
    await session.execute(update(t).where(t.provisional_entity_id == source_id).values(provisional_entity_id=target_id))
    self_merge = t.provisional_entity_id == t.entity_id
    await session.execute(delete(t).where(self_merge, t.status == EntityMatchStatus.PENDING))
    await session.execute(update(t).where(self_merge).values(provisional_entity_id=None))
    return moved


# One-value person fields: two different values need an analyst's choice.
PERSON_MERGE_FIELDS = ("date_of_birth", "sex", "place_of_birth")


async def fold_entity(
    session: AsyncSession,
    *,
    source_id: str,
    target_id: str,
    choices: dict[str, object] | None = None,
    keep_target_on_conflict: bool = False,
) -> dict[str, int]:
    """Fold entity ``source_id`` into ``target_id``: repoint, keep its names and datasets, delete it.

    The display name is re-picked from both sides' spellings (`cipher.names.pick_display_name`)
    unless either name is locked (set by an analyst or verified; the target's wins). Every other
    name joins the aliases and the target is re-keyed, so the next resolution pass matches the old
    spelling straight to the survivor. Notes are joined
    and `is_verified` is kept if either was. For a person, faces and face matches move and
    `nationalities` are joined and `date_of_birth` / `sex` / `place_of_birth` combined: an empty side takes the other's value; two different
    values need `choices` (an analyst merge) unless `keep_target_on_conflict` (automatic merges,
    whose scoring already counts a date-of-birth mismatch against them). Runs in the caller's
    transaction; does not commit.

    Raises:
        ValueError: if the ids are equal, either entity is missing, or the types differ.
        MergeConflictError: two different one-value person fields and no choice for them.
    """
    if source_id == target_id:
        raise ValueError("cannot merge an entity into itself")
    rows = (await session.execute(select(EntityTable).where(EntityTable.id.in_([source_id, target_id])))).scalars()
    by_id = {r.id: r for r in rows}
    source, target = by_id.get(source_id), by_id.get(target_id)
    if source is None or target is None:
        raise ValueError(f"entity not found: {source_id if source is None else target_id}")
    if source.entity_type != target.entity_type:
        raise ValueError(f"cannot merge a {source.entity_type} into a {target.entity_type}")

    person_values = (
        await _person_values(
            session,
            source_id=source_id,
            target_id=target_id,
            choices=choices or {},
            keep_target_on_conflict=keep_target_on_conflict,
        )
        if target.entity_type == EntityType.PERSON
        else None
    )
    source_names = [n for n in [source.display_name, *(source.aliases or [])] if n]
    moved = await repoint_entity_references(session, source_id=source_id, target_id=target_id)
    if person_values is not None:
        moved |= await _move_faces(session, source_id=source_id, target_id=target_id)
    moved["emblems"] = await PostgresEmblemRepository(session).repoint(source_id=source_id, target_id=target_id)
    await session.execute(delete(EntityTable).where(EntityTable.id == source_id))

    if is_name_locked(target) or target.entity_type not in (EntityType.PERSON, EntityType.ORGANIZATION):
        display_name = target.display_name
    elif is_name_locked(source):
        display_name = source.display_name
    else:
        counts, own = (await name_spellings(session, [target_id])).get(target_id, (Counter(), set()))
        display_name = best_name(target, counts, own, extra_names=tuple(source_names), same_key_only=False)
    aliases = _merged_aliases(
        display_name, [n for n in [target.display_name, *(target.aliases or []), *source_names] if n]
    )
    await session.execute(
        update(EntityTable)
        .where(EntityTable.id == target_id)
        .values(
            display_name=display_name,
            display_name_normalized=normalize_name(display_name) if display_name else "",
            aliases=aliases,
            dataset_ids=list(dict.fromkeys([*target.dataset_ids, *source.dataset_ids])),
            notes="\n\n".join(n for n in [target.notes, source.notes] if n) or None,
            is_verified=target.is_verified or source.is_verified,
            is_display_name_set=target.is_display_name_set or source.is_display_name_set,
            is_type_set=target.is_type_set or source.is_type_set,
        )
    )
    if person_values:
        await session.execute(update(PersonTable).where(PersonTable.id == target_id).values(**person_values))
    await refresh_entity_name_keys(
        session,
        entity_id=target_id,
        entity_type=target.entity_type,
        display_name=display_name,
        aliases=aliases,
    )
    return moved


async def _person_values(
    session: AsyncSession,
    *,
    source_id: str,
    target_id: str,
    choices: dict[str, object],
    keep_target_on_conflict: bool,
) -> dict[str, object]:
    """The survivor's one-value person fields, or `MergeConflictError` when an analyst must choose."""
    people = {
        p.id: p
        for p in (
            await session.execute(select(PersonTable).where(PersonTable.id.in_([source_id, target_id])))
        ).scalars()
    }
    target, source = people.get(target_id), people.get(source_id)
    values, conflicts = {}, []
    for field in PERSON_MERGE_FIELDS:
        mine = getattr(target, field) if target else None
        theirs = getattr(source, field) if source else None
        if field in choices:
            values[field] = choices[field]
        elif mine is None and theirs is not None:
            values[field] = theirs
        elif mine is not None and theirs is not None and mine != theirs and not keep_target_on_conflict:
            conflicts.append({"field": field, "target_value": _plain(mine), "source_value": _plain(theirs)})
    if conflicts:
        raise MergeConflictError(conflicts)
    nationalities = [*(target.nationalities if target else []), *(source.nationalities if source else [])]
    if nationalities:
        values["nationalities"] = list(dict.fromkeys(nationalities))
    return values


def _plain(value: object) -> str:
    """A conflict value as the wire shows it (ISO date, enum value)."""
    if isinstance(value, date | time):
        return value.isoformat()
    if isinstance(value, Enum):
        return str(value.value)
    return str(value)


async def _move_faces(session: AsyncSession, *, source_id: str, target_id: str) -> dict[str, int]:
    """Move a person's faces and face matches; moved faces lose their representative / primary flags."""
    faces = affected_rows(
        await session.execute(
            update(FaceTable)
            .where(FaceTable.person_id == source_id)
            .values(person_id=target_id, is_representative=False, is_primary=False)
        )
    )
    await session.execute(
        delete(FaceMatchTable).where(
            FaceMatchTable.person_id == source_id,
            FaceMatchTable.face_id.in_(select(FaceMatchTable.face_id).where(FaceMatchTable.person_id == target_id)),
        )
    )
    matches = affected_rows(
        await session.execute(
            update(FaceMatchTable).where(FaceMatchTable.person_id == source_id).values(person_id=target_id)
        )
    )
    return {"faces": faces, "face_matches": matches}


def _merged_aliases(display_name: str | None, names: list[str]) -> list[str]:
    """Order-preserving, case-insensitive union of ``names`` minus the display name itself."""
    seen = {(display_name or "").casefold()}
    out = []
    for name in names:
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            out.append(name)
    return out
