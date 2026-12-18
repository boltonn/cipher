"""Keep the read-model indices current after API writes, before the response returns.

`track_changes` records which tables a session's writes touch (ORM flushes, Core statements, raw SQL) and
switches on Postgres's capture of deleted rows (`postgres/deletions.py`), which sees every delete: raw SQL,
trigger functions and `ON DELETE CASCADE` included. After each commit, `project_changes` re-projects the
indices built from those tables (rows changed since the watermark, `refresh=wait_for`) and deletes the
documents of the deleted rows; past `RECONCILE_OVER` of them it reconciles the index instead. Parents of
deleted child rows are marked changed by triggers (`PARENT_TOUCHES`). See docs/datastores.md §2.
"""

import re
from collections.abc import Sequence

from sqlalchemy import Connection, Delete, Insert, TableClause, TextClause, Update, event, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import ORMExecuteState, Session

from cipher.datastores.elasticsearch.read_model import bulk_delete
from cipher.datastores.elasticsearch.sync import Projection, projections_for_tables, sync
from cipher.datastores.postgres.deletions import CAPTURE_SETTING, TAKE_DELETED_SQL
from cipher.datastores.postgres.scope import current_scope, restrict_to
from elasticsearch import AsyncElasticsearch

_CHANGED = "cipher_changed_tables"
_DELETED = "cipher_deleted_rows"
# Tables a raw SQL statement writes (`ON CONFLICT ... DO UPDATE SET` has no table after UPDATE).
RECONCILE_OVER = 10_000
_RAW_WRITE = re.compile(r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+(?!SET\b)([a-z_][a-z0-9_]*)", re.IGNORECASE)


def track_changes(session: AsyncSession) -> None:
    """Record the tables this session writes, and every row deleted from an indexed table (`postgres/deletions.py`)."""
    sync_session = session.sync_session
    sync_session.info.setdefault(_CHANGED, set())
    sync_session.info.setdefault(_DELETED, set())

    @event.listens_for(sync_session, "after_begin")
    def _capture(_s: Session, _transaction: object, connection: Connection) -> None:
        connection.exec_driver_sql(f"SELECT set_config('{CAPTURE_SETTING}', 'on', true)")

    @event.listens_for(sync_session, "before_flush")
    def _flushed(s: Session, *_: object) -> None:
        for obj in (*s.new, *s.dirty, *s.deleted):
            table = getattr(obj, "__tablename__", None)
            if table:
                s.info[_CHANGED].add(table)

    @event.listens_for(sync_session, "do_orm_execute")
    def _executed(state: ORMExecuteState) -> None:
        statement = state.statement
        if isinstance(statement, TextClause):
            state.session.info[_CHANGED].update(name.lower() for name in _RAW_WRITE.findall(statement.text))
        elif isinstance(statement, Insert | Update | Delete) and isinstance(statement.table, TableClause):
            state.session.info[_CHANGED].add(statement.table.name)

    def _take_deleted(s: Session, *_: object) -> None:
        if not s.in_transaction():
            return
        for table, row_id in s.connection().execute(text(TAKE_DELETED_SQL)).tuples():
            s.info[_CHANGED].add(table)
            s.info[_DELETED].add((table, row_id))

    # before the commit's flush (raw SQL deletes so far), then after each flush (the ORM's, and their cascades)
    event.listen(sync_session, "before_commit", _take_deleted)
    event.listen(sync_session, "after_flush_postexec", _take_deleted)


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
            source_table = projection.all_ids_sql.split(" FROM ")[1].split()[0].strip('"')
            gone = [row_id for table, row_id in deleted if table == source_table]
            if len(gone) > RECONCILE_OVER:  # a dataset's worth: one pass over the index beats id-by-id deletes
                await sync(session, client, projection, refresh="wait_for", reconcile=True)
            elif gone:
                await bulk_delete(client, projection.spec.alias, gone, refresh="wait_for")
        if session.in_transaction():
            await session.commit()
    finally:
        restrict_to(scope)
