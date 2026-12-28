"""Record each enrichment workflow invocation into `enrichment_run`.

Before the run starts, PROCESSING claims left by a run that is no longer alive (no fresh
heartbeat), or by this one before it was paused or lost, are returned to PENDING so this run
picks them up, and dead runs' rows are closed. Runs still beating -- another host or terminal
on the same step -- keep theirs.

While the block runs, its row's `date_heartbeat` is stamped every `HEARTBEAT_SECONDS`, and
every claim made through `mark_processing` records this run's id (`enrichment.run_id`).

Launched by `cipher worker`, a command finds its plan step in `CIPHER_RUN_ID` and records
into that row instead of opening a new one.

A workflow that halts on purpose (e.g. its model server went away) raises
`RunStoppedError` after returning its claims to the queue: the run is recorded
`stopped`, not `failed` -- nothing about the files themselves went wrong. Ctrl-C or
SIGTERM also closes the row `stopped` (`cancelled` when it was being cancelled).

Wrap an enrichment command body in `record_run(...)` and set `run.units` to the
count the workflow returns. The row is written on its own session so a workflow
rollback never loses the timing record, and a failing workflow still leaves a
`failed` row (with the error) behind for calibration and audit.
"""

import asyncio
import os
import signal
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from cipher.datastores.postgres.repositories import PostgresEnrichmentRepository, PostgresEnrichmentRunRepository
from cipher.datastores.postgres.repositories.enrichment import claiming_run_id
from cipher.orchestration.session import get_async_engine_from_settings
from cipher.schemas.ingestion.enrichment import EnrichmentType
from cipher.schemas.ingestion.run_plan import HEARTBEAT_SECONDS
from cipher.schemas.interaction.llm import LlmUnreachableError
from cipher.utils.computer import computer_name

RUN_ID_ENV = "CIPHER_RUN_ID"
RUN_CLOCK_ENV = "CIPHER_RUN_CLOCK"
"""`time.monotonic()` when the worker started the step. Runs are timed with it, not with their dates: it stands
still while the computer sleeps, so a closed lid doesn't look like slow work."""


class RunStoppedError(RuntimeError):
    """A run halted before draining its queue; the unprocessed files are back in it for the next run."""


async def stop_if_llm_unreachable[T](calls: Awaitable[T], *, session: AsyncSession, enrichment_ids: list[str]) -> T:
    """Await a batch's LLM calls; when the server stays down, put the batch back in the queue and stop the run."""
    try:
        return await calls
    except LlmUnreachableError as exc:
        await PostgresEnrichmentRepository(session=session).release_claims(enrichment_ids)
        await session.commit()
        raise RunStoppedError(
            f"{exc}. Put {len(enrichment_ids)} claimed files back in the queue; re-run once it answers."
        ) from exc


@dataclass
class RunTally:
    """Mutable handle the caller sets `units` on before the block exits (`run_id` for live progress)."""

    units: int = 0
    run_id: str = ""
    """Set before the block runs."""


def progress_writer(run_id: str) -> Callable[[dict], Awaitable[None]]:
    """An async callback replacing a run's `progress` (each write on its own session)."""
    engine = get_async_engine_from_settings()

    async def write(progress: dict) -> None:
        async with AsyncSession(engine) as session:
            await PostgresEnrichmentRunRepository(session=session).set_progress(run_id, progress)
            await session.commit()

    return write


@asynccontextmanager
async def keep_alive(engine: AsyncEngine, run_id: str) -> AsyncIterator[None]:
    """Stamp a run's heartbeat in the background, and turn SIGTERM into a cancellation of this task."""

    async def beat() -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            try:
                async with AsyncSession(engine) as session:
                    await PostgresEnrichmentRunRepository(session=session).heartbeat([run_id])
                    await session.commit()
            except Exception as exc:  # a missed beat is retried on the next tick
                logger.warning(f"Heartbeat for run {run_id} failed: {exc}")

    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    handles_sigterm = threading.current_thread() is threading.main_thread() and task is not None
    if handles_sigterm:
        loop.add_signal_handler(signal.SIGTERM, task.cancel)
    beater = asyncio.create_task(beat())
    try:
        yield
    finally:
        beater.cancel()
        with suppress(asyncio.CancelledError):
            await beater
        if handles_sigterm:
            loop.remove_signal_handler(signal.SIGTERM)


@asynccontextmanager
async def record_run(
    *,
    enrichment_type: str,
    dataset_id: str | None,
    device: str = "na",
    unit: str = "file",
    params: dict | None = None,
) -> AsyncIterator[RunTally]:
    """Reset orphaned claims, open (or adopt) an `enrichment_run` row, yield a tally, close it terminal on exit."""
    engine = get_async_engine_from_settings()
    tally = RunTally()
    planned_id = os.environ.get(RUN_ID_ENV)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        reset_count = 0
        if enrichment_type in EnrichmentType._value2member_map_:  # steps like staging claim no files
            reset_count = await PostgresEnrichmentRepository(session=session).reset_stuck_enrichments(
                enrichment_type=EnrichmentType(enrichment_type), dataset_id=dataset_id, starting_run_id=planned_id
            )
            await session.commit()
        if reset_count:
            logger.info(f"Reset {reset_count} orphaned {enrichment_type} claim(s) from an interrupted run to pending")
        repo = PostgresEnrichmentRunRepository(session=session)
        await repo.close_interrupted_runs(enrichment_type=str(enrichment_type), dataset_id=dataset_id)
        await session.commit()
        claimed = os.environ.get(RUN_CLOCK_ENV)
        if planned_id and await repo.adopt_run(
            planned_id,
            enrichment_type=str(enrichment_type),
            device=str(device),
            unit=str(unit),
            computer=computer_name(),
            startup_seconds=time.monotonic() - float(claimed) if claimed else None,
        ):
            run_id = planned_id
        else:
            run_id = await repo.start_run(
                enrichment_type=str(enrichment_type),
                dataset_id=dataset_id,
                device=str(device),
                unit=str(unit),
                params=params or {},
                computer=computer_name(),
            )
        await session.commit()
        tally.run_id = run_id
        began = time.monotonic()

        async def finish(status: str, error_message: str | None = None) -> None:
            await repo.finish_run(
                run_id,
                unit_count=tally.units,
                status=status,
                error_message=error_message,
                duration_seconds=time.monotonic() - began,
            )
            await session.commit()

        token = claiming_run_id.set(run_id)
        try:
            async with keep_alive(engine, run_id):
                yield tally
        except RunStoppedError as exc:
            await finish("stopped", str(exc)[:2000])
            raise
        except (asyncio.CancelledError, KeyboardInterrupt):
            await finish("stopped", "interrupted")
            raise
        except Exception as exc:
            await finish("failed", f"{type(exc).__name__}: {exc}"[:2000])
            raise
        finally:
            claiming_run_id.reset(token)
        await finish("completed")
        logger.debug(f"enrichment_run {run_id}: {enrichment_type} {tally.units} {unit}(s) on {device}")
