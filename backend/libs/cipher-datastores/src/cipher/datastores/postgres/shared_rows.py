"""Deleting rows that several datasets share: nobody deletes a row out from under a dataset they aren't in.

A row a user deletes goes only when every dataset holding it is one they are a member of; otherwise it just
leaves their datasets and stays for the others. Unrestricted callers (admins, pipelines) delete outright.
Deleting a dataset follows the same rule (`cipher_dataset_detach`, `tables/access.py`), as does a per-dataset
reset: `delete_or_detach_dataset`.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import TextClause, delete, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.scope import current_scope
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.mention import MentionTable


@dataclass
class Removed:
    """Ids of the rows deleted and of the shared ones that only left some datasets."""

    deleted: list[str] = field(default_factory=list)
    detached: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        """Whether any row was deleted or detached."""
        return bool(self.deleted or self.detached)


def _without(datasets: list[str]) -> TextClause:
    """`dataset_ids` minus `datasets`, for an UPDATE's SET."""
    return text("ARRAY(SELECT d FROM unnest(dataset_ids) AS d WHERE d <> ALL (CAST(:gone AS text[])))").bindparams(
        gone=datasets
    )


async def _remove(session: AsyncSession, table: Any, where: list[Any], datasets: list[str]) -> Removed:
    """Delete the rows held only by `datasets`; take `datasets` off the rest. Caller commits."""
    deleted = await session.execute(
        delete(table).where(*where, table.dataset_ids.contained_by(datasets)).returning(table.id)
    )
    detached = await session.execute(
        update(table)
        .where(*where, table.dataset_ids.overlap(datasets))
        .values(dataset_ids=_without(datasets))
        .returning(table.id)
        .execution_options(synchronize_session=False)
    )
    return Removed(deleted=list(deleted.scalars()), detached=list(detached.scalars()))


async def delete_or_detach(session: AsyncSession, table: Any, *where: Any) -> Removed:
    """Delete the rows `where` selects for the caller: all of them unrestricted, else only in their datasets.

    A restricted caller's row held by a dataset they aren't a member of loses only their datasets. When an
    entity is taken off datasets, so are its edges there, and its mentions found only there are unresolved.
    Caller commits.

    Args:
        session: Postgres session.
        table: A table with `id` and `dataset_ids` (entity, entity_relationship, event, location).
        *where: Which rows.

    Returns:
        The deleted and the detached ids.
    """
    scope = current_scope()
    if scope is None:
        deleted = await session.execute(delete(table).where(*where).returning(table.id))
        return Removed(deleted=list(deleted.scalars()))
    datasets = sorted(scope.writable)
    removed = await _remove(session, table, list(where), datasets)
    if table is EntityTable and removed.detached:
        await detach_entities(session, entity_ids=removed.detached, datasets=datasets)
    return removed


async def detach_entities(session: AsyncSession, *, entity_ids: list[str], datasets: list[str]) -> None:
    """After entities leave `datasets`: their edges there leave too, and mentions found only there unresolve."""
    touches = EntityRelationshipTable.src_entity_id.in_(entity_ids) | EntityRelationshipTable.dst_entity_id.in_(
        entity_ids
    )
    await _remove(session, EntityRelationshipTable, [touches], datasets)
    await session.execute(
        update(MentionTable)
        .where(
            MentionTable.entity_id.in_(entity_ids),
            MentionTable.dataset_ids.contained_by(datasets),
        )
        .values(entity_id=None)
        .execution_options(synchronize_session=False)
    )


async def delete_or_detach_dataset(session: AsyncSession, table: Any, *where: Any, dataset_id: str) -> Removed:
    """A per-dataset reset: delete the rows `where` selects that only `dataset_id` holds, take it off the rest.

    Caller commits.
    """
    return await _remove(
        session, table, [*where, table.dataset_ids.overlap([dataset_id])], [dataset_id]
    )
