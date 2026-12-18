"""Keep the read-model indices current after API writes, before the response returns.

`track_changes` records which tables a session's writes touch (ORM flushes and Core statements); after
each commit, `project_changes` re-projects the indices built from those tables (rows changed since the
watermark, `refresh=wait_for`) and deletes documents for rows the ORM deleted. Bulk Core deletes are
captured by selecting their ids just before the statement runs; parents of deleted child rows are
marked changed by triggers (`PARENT_TOUCHES`); documents of rows removed by `ON DELETE CASCADE` go on
the next `cipher sync-search`, which reconciles whenever an index holds more documents than rows. See docs/datastores.md §2.
"""

from collections.abc import Sequence

from sqlalchemy import Delete, Insert, TableClause, Update, event, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import ORMExecuteState, Session

from cipher.datastores.elasticsearch.read_model import bulk_delete
from cipher.datastores.elasticsearch.sync import Projection, projections_for_tables, sync
from cipher.datastores.postgres.scope import current_scope, restrict_to
from elasticsearch import AsyncElasticsearch

_CHANGED = "cipher_changed_tables"
_DELETED = "cipher_deleted_rows"


def track_changes(session: AsyncSession) -> None:
    """Record the tables (and ORM-deleted rows) this session writes."""
    sync_session = session.sync_session
    sync_session.info.setdefault(_CHANGED, set())
    sync_session.info.setdefault(_DELETED, set())

    @event.listens_for(sync_session, "before_flush")
    def _flushed(s: Session, *_: object) -> None:
        for obj in (*s.new, *s.dirty, *s.deleted):
            table = getattr(obj, "__tablename__", None)
            if table:
                s.info[_CHANGED].add(table)
        for obj in s.deleted:
            if getattr(obj, "__tablename__", None) and getattr(obj, "id", None):
                s.info[_DELETED].add((obj.__tablename__, obj.id))

    @event.listens_for(sync_session, "do_orm_execute")
    def _executed(state: ORMExecuteState) -> None:
        statement = state.statement
        if not isinstance(statement, Insert | Update | Delete):
            return
        table = statement.table
        if not isinstance(table, TableClause):
            return
        state.session.info[_CHANGED].add(table.name)
        if isinstance(statement, Delete) and "id" in table.c and statement.whereclause is not None:
            ids = state.session.execute(select(table.c.id).where(statement.whereclause)).scalars()
            state.session.info[_DELETED].update((table.name, row_id) for row_id in ids)


async def project_changes(session: AsyncSession, client: AsyncElasticsearch, projections: Sequence[Projection]) -> None:
    """Bring the indices the last commit affected up to date, waiting until they are searchable.

    Runs unrestricted, like `cipher sync-search`: a document is built from every row behind it (an entity's
    evidence in every dataset), not only those the writer can see, and every row changed since the
    watermark is projected. Nothing read here is returned to the request.
    """
    info = session.sync_session.info
    tables, deleted = set(info.get(_CHANGED, ())), set(info.get(_DELETED, ()))
    info[_CHANGED], info[_DELETED] = set(), set()
    if not tables:
        return
    scope = current_scope()
    restrict_to(None)
    try:
        for projection in projections_for_tables(projections, tables):
            await sync(session, client, projection, refresh="wait_for", reconcile=False)
            source_table = projection.all_ids_sql.split(" FROM ")[1].split()[0]
            gone = [row_id for table, row_id in deleted if table == source_table]
            if gone:
                await bulk_delete(client, projection.spec.alias, gone, refresh="wait_for")
        if session.in_transaction():
            await session.commit()
    finally:
        restrict_to(scope)
