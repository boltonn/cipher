"""Index lookups that stay fast under row-level security, on any Postgres (`LOOKUP_FUNCTIONS`, tables/access.py)."""

from typing import Literal

from sqlalchemy import BigInteger, ColumnElement, Select, column, func, select

from cipher.datastores.postgres.scope import current_scope
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.selector import SelectorTable

MIN_INDEXED_LENGTH = 3
"""Shorter text has no trigram to look up and matches most rows: reading them directly is quicker."""

FileLookup = Literal["meaningful_hash", "conversation_id", "subject_like", "filename_like"]


def files_where(condition: ColumnElement[bool], *, lookup: FileLookup, wanted: str) -> ColumnElement[bool]:
    """`condition` on `file`, or for a restricted request the same lookup by function (`wanted`: value or pattern)."""
    if current_scope() is None:
        return condition
    return FileTable.id.in_(select(func.cipher_find_files(lookup, wanted)))


def entities_where(
    condition: ColumnElement[bool], *, name: str, name_like: str | None, min_similarity: float
) -> ColumnElement[bool]:
    """`condition` on `entity`'s name, or for a restricted request the same lookup by function."""
    if current_scope() is None or len(name) < MIN_INDEXED_LENGTH:
        return condition
    return EntityTable.id.in_(select(func.cipher_find_entities(name, name_like, min_similarity)))


def selector_counts_query(dataset_ids: list[str] | None) -> Select:
    """Selectors in these datasets (all the reader can see, if none) counted by (type, subtype)."""
    if current_scope() is not None:
        counts = func.cipher_selector_counts(dataset_ids or None).table_valued(
            column("selector_type", SelectorTable.selector_type.type),
            column("selector_subtype", SelectorTable.selector_subtype.type),
            column("selector_count", BigInteger),
        )
        return select(counts)
    query = select(SelectorTable.selector_type, SelectorTable.selector_subtype, func.count())
    if dataset_ids:
        query = query.where(SelectorTable.dataset_ids.overlap(dataset_ids))
    return query.group_by(SelectorTable.selector_type, SelectorTable.selector_subtype)
