"""Project Postgres rows into the Elasticsearch read-model indices (`cipher sync-search`).

Each index has one `Projection`: how to build documents for a set of ids, which SQL finds the ids
changed since a time (its own rows plus cascades, e.g. an entity when its mentions change), and the
SQL listing every id (for rebuilds and for removing documents whose rows are gone). Change times come
from the `cipher_touch` trigger (`postgres/tables/changes.py`). See docs/datastores.md §2.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from tqdm import tqdm

from cipher.datastores.elasticsearch.read_model import (
    IndexSpec,
    all_ids,
    bulk_delete,
    bulk_upsert,
    create_index,
    ensure_index,
    get_watermark,
    set_watermark,
    swap_alias,
)
from elasticsearch import AsyncElasticsearch

OVERLAP = timedelta(minutes=2)
"""Re-read this much before the watermark: a transaction's rows carry its update time, not its commit time."""
BATCH = 500

Build = Callable[[AsyncSession, list[str]], Awaitable[list[tuple[str, dict]]]]


@dataclass(frozen=True)
class Projection:
    """How one index is built from Postgres."""

    spec: IndexSpec
    repository: str
    build: Build
    all_ids_sql: str
    changed_sql: Sequence[str]
    dataset_ids_sql: str | None = None
    tables: frozenset[str] = field(default_factory=frozenset)


@dataclass
class SyncResult:
    """What one projection run did."""

    index: str
    written: int = 0
    deleted: int = 0


async def _ids(session: AsyncSession, sql: str, **params: object) -> list[str]:
    return [row[0] for row in (await session.execute(text(sql), params)).all() if row[0] is not None]


async def _changed_ids(session: AsyncSession, projection: Projection, since: datetime) -> list[str]:
    found: dict[str, None] = {}
    for sql in projection.changed_sql:
        found.update(dict.fromkeys(await _ids(session, sql, since=since)))
    return list(found)


async def _write(
    session: AsyncSession,
    client: AsyncElasticsearch,
    projection: Projection,
    index: str,
    ids: list[str],
    refresh: bool | str,
) -> SyncResult:
    result = SyncResult(index=projection.spec.alias)
    with tqdm(total=len(ids), desc=projection.spec.alias, unit=" doc", disable=len(ids) < BATCH) as bar:
        for start in range(0, len(ids), BATCH):
            batch = ids[start : start + BATCH]
            docs = await projection.build(session, batch)
            result.written += await bulk_upsert(client, index, docs, refresh=refresh)
            gone = set(batch) - {doc_id for doc_id, _ in docs}
            if gone:
                result.deleted += await bulk_delete(client, index, gone, refresh=refresh)
            bar.update(len(batch))
    return result


_WATERMARK_SQL = """
SELECT least(clock_timestamp(), (
    SELECT min(xact_start) FROM pg_stat_activity
    WHERE datname = current_database() AND backend_xid IS NOT NULL AND pid <> pg_backend_pid()
))
"""


async def _now(session: AsyncSession) -> datetime:
    """Where this sync's watermark goes: now, or the start of the oldest transaction still writing.

    Rows carry their transaction's time, not its commit time, so a long pipeline transaction that
    commits after this sync must still count as changed on the next one.
    """
    return (await session.execute(text(_WATERMARK_SQL))).scalar_one()


async def sync(
    session: AsyncSession,
    client: AsyncElasticsearch,
    projection: Projection,
    *,
    rebuild: bool = False,
    dataset_id: str | None = None,
    since: datetime | None = None,
    reconcile: bool | None = None,
    refresh: bool | str = False,
) -> SyncResult:
    """Bring one index up to date with Postgres.

    Args:
        session: Postgres session to read from.
        client: Elasticsearch client.
        projection: The index to sync.
        rebuild: Fill a new index from every row, then swap the alias (mapping changes).
        dataset_id: Re-project only this dataset's rows.
        since: Re-project rows changed after this time instead of after the index's watermark.
        reconcile: Delete documents whose rows no longer exist. None (the default) does so only when the
            index holds more documents than Postgres has rows, which a cheap count shows.
        refresh: Elasticsearch refresh policy for the writes (`"wait_for"` after an API write).
    """
    started = await _now(session)
    if rebuild:
        index = await create_index(client, projection.spec)
        result = await _write(session, client, projection, index, await _ids(session, projection.all_ids_sql), refresh)
        await set_watermark(client, index, started)
        await swap_alias(client, projection.spec, index)
        return result
    await ensure_index(client, projection.spec)
    index = projection.spec.alias
    if dataset_id is not None and projection.dataset_ids_sql is not None:
        ids = await _ids(session, projection.dataset_ids_sql, dataset_id=dataset_id)
    else:
        watermark = since or await get_watermark(client, index)
        ids = (
            await _changed_ids(session, projection, watermark - OVERLAP)
            if watermark
            else await _ids(session, projection.all_ids_sql)
        )
    result = await _write(session, client, projection, index, ids, refresh)
    if reconcile is None and dataset_id is None:
        reconcile = await _has_extra_documents(session, client, projection)
    if reconcile:
        stale = await all_ids(client, index) - set(await _ids(session, projection.all_ids_sql))
        result.deleted += await bulk_delete(client, index, stale, refresh=refresh)
    if dataset_id is None and since is None:
        await set_watermark(client, index, started)
    if result.written or result.deleted:
        logger.info(f"{index}: {result.written} written, {result.deleted} deleted")
    return result


async def _has_extra_documents(session: AsyncSession, client: AsyncElasticsearch, projection: Projection) -> bool:
    """Whether the index has more documents than Postgres has rows (a row was deleted outside the API)."""
    await client.indices.refresh(index=projection.spec.alias)
    documents = (await client.count(index=projection.spec.alias))["count"]
    rows = (await session.execute(text(f"SELECT count(*) FROM ({projection.all_ids_sql}) ids"))).scalar_one()
    return documents > rows


def projections_for_tables(projections: Sequence[Projection], tables: set[str]) -> list[Projection]:
    """The projections a change to any of `tables` affects."""
    return [projection for projection in projections if projection.tables & tables]
