"""Progress bars for `CREATE INDEX`, read from Postgres's own `pg_stat_progress_create_index` view."""

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from tqdm import tqdm

_PROGRESS_SQL = text(
    "SELECT phase, blocks_done, blocks_total, tuples_done, tuples_total "
    "FROM pg_stat_progress_create_index WHERE pid = :pid"
)


async def _follow(engine: AsyncEngine, *, pid: int, bar: tqdm, poll_seconds: float) -> None:
    async with engine.connect() as watcher:
        phase = None
        while True:
            row = (await watcher.execute(_PROGRESS_SQL, {"pid": pid})).first()
            await watcher.rollback()
            if row is not None:
                done, total = (row[1], row[2]) if row[2] else (row[3], row[4])
                if row[0] != phase:
                    phase = row[0]
                    bar.reset(total=total or None)
                    bar.set_postfix_str(phase.removeprefix("building index: "))
                bar.total = total or None
                bar.n = done or 0
                bar.refresh()
            await asyncio.sleep(poll_seconds)


async def execute_with_index_progress(
    connection: AsyncConnection, statement: str, *, desc: str, poll_seconds: float = 2.0
) -> None:
    """Run a `CREATE INDEX` on `connection` with a tqdm bar that follows Postgres's report of the build.

    The bar's total is the table's blocks while Postgres scans the table and its tuples while it sorts or
    loads them; the phase shows after the bar. Index types that report nothing show the elapsed time.

    Args:
        connection: Connection that runs the statement (its transaction is the caller's).
        statement: The `CREATE INDEX` SQL.
        desc: Bar label.
        poll_seconds: How often the bar reads the progress view.
    """
    pid = (await connection.execute(text("SELECT pg_backend_pid()"))).scalar_one()
    with tqdm(desc=desc, unit="") as bar:
        follower = asyncio.create_task(_follow(connection.engine, pid=pid, bar=bar, poll_seconds=poll_seconds))
        try:
            await connection.execute(text(statement))
        finally:
            follower.cancel()
            await asyncio.gather(follower, return_exceptions=True)
