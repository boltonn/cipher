"""Read/write the `enrichment_run` audit + calibration log, and the run-plan steps that live in it."""

import json
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from loguru import logger
from pydantic.alias_generators import to_camel
from sqlalchemy import ColumnElement, and_, func, literal, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories.step_findings import step_findings
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.enrichment import EnrichmentTable
from cipher.datastores.postgres.tables.enrichment_run import EnrichmentRunTable
from cipher.datastores.postgres.tables.extracted_text import ExtractedTextTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.utils import affected_rows
from cipher.schemas.ingestion.dataset_request import ANALYTIC_PARAM_MODELS
from cipher.schemas.ingestion.enrichment import EnrichmentType, FiletypeSelection, ProcessingStatus
from cipher.schemas.ingestion.estimation import (
    ENGINE_OPTIONS,
    TEXT_SIZED_STEPS,
    RateStat,
    RunDevice,
    SweepBacklog,
    engine_option,
    files_to_read,
    work_unit,
)
from cipher.schemas.ingestion.run_plan import (
    DATASET_WIDE_STEPS,
    FINISHED,
    HEARTBEAT_TIMEOUT_SECONDS,
    LIST_OPTIONS,
    LIVE,
    NOT_STARTED,
    STAGING_RUN,
    RunStatus,
    StagingParams,
    plan_outlook,
    required_steps,
)
from cipher.schemas.ingestion.start import STAGING_STEPS

_LIVE = [status.value for status in LIVE]
_NOT_STARTED = [status.value for status in NOT_STARTED]

_SWEEP_BACKLOGS = text(
    """
    WITH found AS (
        SELECT ARRAY['face_matching', 'face_clustering'] AS steps, count(*) AS total, max(date_created) AS newest
        FROM face
        WHERE dataset_ids @> ARRAY[CAST(:dataset_id AS text)] AND person_id IS NULL AND date_rejected IS NULL
        UNION ALL
        SELECT ARRAY['emblem_matching'], count(*), max(date_created) FROM emblem
        WHERE dataset_ids @> ARRAY[CAST(:dataset_id AS text)] AND entity_id IS NULL AND date_rejected IS NULL
        UNION ALL
        SELECT ARRAY['emblem_detection'], count(*), max(date_loaded) FROM file
        WHERE dataset_id = :dataset_id AND filetype_group = 'image'
        UNION ALL
        SELECT ARRAY['table_extraction'], count(*), max(date_loaded) FROM file
        WHERE dataset_id = :dataset_id AND filetype = ANY(:tables)
    ), last_run AS (
        SELECT enrichment_type, max(date_started) AS date_started FROM enrichment_run
        WHERE dataset_id = :dataset_id AND status = 'completed'
        GROUP BY enrichment_type
    )
    SELECT step, total, last_run.date_started IS NULL OR coalesce(newest > last_run.date_started, false) AS is_new
    FROM found CROSS JOIN unnest(steps) AS step
    LEFT JOIN last_run ON enrichment_type = step
    """
)

_LARGE_ENOUGH = 0.5
"""A run's speed counts from this share of the most work timed at once: smaller runs are mostly start-up."""

_PACE_AFTER_SECONDS = 10
"""How long an analytic has to be at work before its own pace says when it is done."""


def _created(row: EnrichmentRunTable) -> datetime:
    return row.date_created


def _stale_before() -> datetime:
    return datetime.now(UTC) - timedelta(seconds=HEARTBEAT_TIMEOUT_SECONDS)


# Serialises claims so service caps and one-per-dataset checks can't race; claims are rare.
_CLAIM_LOCK = "SELECT pg_advisory_xact_lock(hashtext('cipher-run-claim'))"

_CAPS_OK = """
NOT EXISTS (
    SELECT 1 FROM unnest(r.services) AS s(name)
    WHERE (SELECT count(*) FROM enrichment_run x WHERE x.status IN ('running', 'cancelling') AND s.name = ANY(x.services))
        >= COALESCE((CAST(:caps AS jsonb) ->> s.name)::int, 1)
)
AND (:strict = false OR r.code_version -> 'approved' ->> 'sha' IS NULL
     OR r.code_version -> 'approved' ->> 'sha' = :sha)
"""

# On a GPU the local LLM shares, a step on the gpu pool and a step calling the LLM never overlap.
_GPU_FREE = """
(:gpu_shared = false OR NOT EXISTS (
    SELECT 1 FROM enrichment_run x WHERE x.status IN ('running', 'cancelling')
      AND ((r.pool = 'gpu' AND 'llm' = ANY(x.services)) OR ('llm' = ANY(r.services) AND x.pool = 'gpu'))
))
"""

# Swapping the LLM in and out of a shared GPU takes minutes, so its steps wait while a gpu step is ready to start.
_GPU_STEPS_FIRST = """
(:gpu_shared = false OR NOT 'llm' = ANY(COALESCE(r.services, '{}')) OR NOT EXISTS (
    SELECT 1 FROM enrichment_run g WHERE g.plan_id = r.plan_id AND g.status = 'queued' AND g.pool = 'gpu'
      AND NOT 'llm' = ANY(COALESCE(g.services, '{}')) AND g.id = ANY(:ready)
))
"""

_NEXT_QUEUED = f"""
SELECT r.id FROM enrichment_run r
WHERE r.status = 'queued' AND r.pool = :pool AND r.dataset_id IS NOT NULL
  AND r.id = ANY(:ready)
  AND NOT (r.enrichment_type = ANY(:dataset_wide) AND EXISTS (
      SELECT 1 FROM enrichment_run x WHERE x.dataset_id = r.dataset_id AND x.enrichment_type = r.enrichment_type
        AND x.status IN ('running', 'cancelling')))
  AND {_CAPS_OK}
  AND {_GPU_FREE}
  AND {_GPU_STEPS_FIRST}
ORDER BY r.date_approved, r.position
LIMIT 1
"""

_JOINABLE = f"""
SELECT r.id FROM enrichment_run r
WHERE r.plan_id IS NOT NULL AND r.status = 'running' AND r.pool = :pool AND r.dataset_id IS NOT NULL
  AND NOT (r.enrichment_type = ANY(:dataset_wide))
  AND (SELECT count(*) FROM enrichment_run x WHERE x.plan_id = r.plan_id AND x.enrichment_type = r.enrichment_type
         AND x.status IN ('running', 'cancelling')) < :max_hosts
  AND NOT EXISTS (SELECT 1 FROM enrichment_run x WHERE x.plan_id = r.plan_id AND x.enrichment_type = r.enrichment_type
         AND x.status IN ('running', 'cancelling') AND split_part(x.worker, ':', 1) = :host)
  AND EXISTS (SELECT 1 FROM enrichment e JOIN file f ON f.id = e.enrichable_id
              WHERE e.enrichment_type = upper(r.enrichment_type) AND e.status = 'PENDING' AND f.dataset_id = r.dataset_id)
  AND {_CAPS_OK}
  AND {_GPU_FREE}
ORDER BY r.date_started
LIMIT 1
"""


class PostgresEnrichmentRunRepository:
    """Postgres implementation for enrichment run records."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def start_run(
        self,
        *,
        enrichment_type: str,
        dataset_id: str | None,
        device: str,
        unit: str,
        params: dict | None = None,
        computer: str | None = None,
    ) -> str:
        """Insert a `running` row and return its id."""
        now = datetime.now(UTC)
        row = EnrichmentRunTable(
            enrichment_type=str(enrichment_type),
            dataset_id=dataset_id,
            device=str(device),
            unit=str(unit),
            params=params or {},
            computer=computer,
            status="running",
            date_created=now,
            date_started=now,
            date_heartbeat=now,
        )
        self.session.add(row)
        await self.session.flush()
        return row.id

    async def adopt_run(
        self,
        run_id: str,
        *,
        enrichment_type: str,
        device: str,
        unit: str,
        computer: str | None = None,
        startup_seconds: float | None = None,
    ) -> bool:
        """Take over a plan step a worker claimed for this process, if it is this analytic and still live.

        Its work begins now: the time since the claim (or `startup_seconds`, when that was timed) went into
        starting up (models, an LLM server).
        """
        now = datetime.now(UTC)
        result = await self.session.execute(
            update(EnrichmentRunTable)
            .where(
                EnrichmentRunTable.id == run_id,
                EnrichmentRunTable.enrichment_type == str(enrichment_type),
                EnrichmentRunTable.status.in_(_LIVE),
            )
            .values(
                device=str(device),
                unit=str(unit),
                computer=computer,
                startup_seconds=func.extract("epoch", literal(now) - EnrichmentRunTable.date_started)
                if startup_seconds is None
                else startup_seconds,
                date_started=now,
                date_heartbeat=now,
            )
        )
        return affected_rows(result) > 0

    async def heartbeat(self, run_ids: list[str], *, log_tails: dict[str, str] | None = None) -> dict[str, str]:
        """Stamp `date_heartbeat` on these live runs; returns each one's status (to notice `cancelling`).

        Args:
            run_ids: The live runs to stamp.
            log_tails: The last lines each run printed, by run id, to show while it runs.
        """
        if not run_ids:
            return {}
        rows = await self.session.execute(
            update(EnrichmentRunTable)
            .where(EnrichmentRunTable.id.in_(run_ids), EnrichmentRunTable.status.in_(_LIVE))
            .values(date_heartbeat=datetime.now(UTC))
            .returning(EnrichmentRunTable.id, EnrichmentRunTable.status)
        )
        statuses = {run_id: status for run_id, status in rows.all()}
        for run_id, tail in (log_tails or {}).items():
            if run_id in statuses:
                await self.session.execute(
                    update(EnrichmentRunTable).where(EnrichmentRunTable.id == run_id).values(log_tail=tail)
                )
        return statuses

    async def close_interrupted_runs(self, *, enrichment_type: str | None = None, dataset_id: str | None = None) -> int:
        """Close live rows whose process is gone (no fresh heartbeat); runs still beating are left alone.

        A plan step a worker lost goes back to `queued` for another worker (`cancelled` if it was
        being cancelled); any other row is marked `stopped`.

        Args:
            enrichment_type: Limit to one analytic; all when omitted.
            dataset_id: Limit to one dataset (with `enrichment_type`).
        """
        lost = [
            EnrichmentRunTable.status.in_(_LIVE),
            or_(EnrichmentRunTable.date_heartbeat.is_(None), EnrichmentRunTable.date_heartbeat < _stale_before()),
        ]
        if enrichment_type is not None:
            lost += [
                EnrichmentRunTable.enrichment_type == str(enrichment_type),
                EnrichmentRunTable.dataset_id == dataset_id,
            ]
        closed = 0
        for where, values in (
            (
                [EnrichmentRunTable.plan_id.is_not(None), EnrichmentRunTable.status == RunStatus.RUNNING.value],
                {"status": RunStatus.QUEUED.value, "error_message": "its worker stopped responding; queued again"},
            ),
            (
                [EnrichmentRunTable.plan_id.is_not(None), EnrichmentRunTable.status == RunStatus.CANCELLING.value],
                {"status": RunStatus.CANCELLED.value, "date_completed": datetime.now(UTC)},
            ),
            (
                [EnrichmentRunTable.plan_id.is_(None)],
                {"status": RunStatus.STOPPED.value, "error_message": "process ended without closing the run"},
            ),
        ):
            result = await self.session.execute(update(EnrichmentRunTable).where(*lost, *where).values(**values))
            closed += affected_rows(result)
        return closed

    async def finish_run(
        self,
        run_id: str,
        *,
        unit_count: int,
        status: str = "completed",
        error_message: str | None = None,
        duration_seconds: float | None = None,
    ) -> None:
        """Stamp a run terminal: unit count, end time, and duration (from the dates unless it was timed).

        Of a completed run, what doesn't grow with the folder counts as starting up: the wait before its first
        files (loading models), and what its first batch took over the pace of the later ones.

        A completed run that processed anything also marks its dataset updated, so "recently updated"
        lists follow processing, not only uploads.
        """
        row = await self.session.get(EnrichmentRunTable, run_id)
        if row is None:
            logger.warning(f"finish_run: no enrichment_run {run_id}")
            return
        now = datetime.now(UTC)
        started = row.date_started
        if started is not None and started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        if row.status == RunStatus.CANCELLING.value and status != RunStatus.COMPLETED.value:
            status = RunStatus.CANCELLED.value
        row.unit_count = int(unit_count or 0)
        row.status = status
        row.error_message = error_message
        row.date_completed = now
        if duration_seconds is None and started:
            duration_seconds = (now - started).total_seconds()
        row.duration_seconds = duration_seconds
        if status == RunStatus.COMPLETED.value and started and duration_seconds:
            files = (
                select(
                    EnrichmentTable.date_started,
                    EnrichmentTable.date_completed,
                    func.min(EnrichmentTable.date_completed).over().label("first_done"),
                )
                .where(
                    EnrichmentTable.run_id == run_id,
                    EnrichmentTable.status.in_([ProcessingStatus.COMPLETED, ProcessingStatus.SKIPPED]),
                    EnrichmentTable.date_started >= started,
                )
                .subquery()
            )
            is_later = files.c.date_completed > files.c.first_done
            wait, first, later, first_count, later_count = (
                await self.session.execute(
                    select(
                        func.extract("epoch", func.min(files.c.date_started) - started),
                        func.extract("epoch", func.min(files.c.first_done) - func.min(files.c.date_started)),
                        func.extract("epoch", func.max(files.c.date_completed) - func.min(files.c.first_done)),
                        func.count().filter(~is_later),
                        func.count().filter(is_later),
                    )
                )
            ).one()
            if first_count:
                pace = float(later) / later_count if later_count else float(first) / first_count
                startup = float(wait) + max(float(first) - pace * first_count, 0)
                # The dates jump when the clock is set; the measured time doesn't.
                startup = max(min(startup, duration_seconds - pace * (first_count + later_count)), 0)
                row.startup_seconds = (row.startup_seconds or 0) + startup
                row.duration_seconds = duration_seconds - startup
        if status == RunStatus.COMPLETED.value and row.enrichment_type in TEXT_SIZED_STEPS:
            row.text_bytes = await self._text_bytes(run_id)
        if status == RunStatus.COMPLETED.value and row.unit_count and row.dataset_id:
            await self.session.execute(
                update(DatasetTable).where(DatasetTable.id == row.dataset_id).values(date_last_updated=now)
            )
        if status == RunStatus.COMPLETED.value and row.dataset_id:
            await self.session.flush()
            found = await step_findings(self.session, step_type=row.enrichment_type, dataset_id=row.dataset_id)
            row.findings = None if found is None else [finding.model_dump(mode="json") for finding in found]
        await self.session.flush()

    async def _text_bytes(self, run_id: str) -> int:
        """Size of the text in the files a run finished."""
        stmt = (
            select(func.coalesce(func.sum(func.octet_length(ExtractedTextTable.content)), 0))
            .join(FileTable, FileTable.text_id == ExtractedTextTable.id)
            .join(EnrichmentTable, EnrichmentTable.enrichable_id == FileTable.id)
            .where(EnrichmentTable.run_id == run_id, EnrichmentTable.status == ProcessingStatus.COMPLETED)
        )
        return int((await self.session.execute(stmt)).scalar_one())

    async def get_rates(
        self,
        *,
        computer: str | None = None,
        min_samples: int = 1,
        params_by_type: dict[EnrichmentType, dict] | None = None,
    ) -> dict[tuple[EnrichmentType, RunDevice], RateStat]:
        """Median / p25 / p75 seconds-per-unit per (enrichment_type, device).

        Only `completed` runs with a positive unit count, recorded in the analytic's own
        work unit, contribute, and none much smaller than the largest (`_LARGE_ENOUGH`) says how long
        a unit takes. Starting up takes as long in a small run, so that is measured from all of them.
        Groups with fewer than `min_samples` runs are dropped.

        Args:
            computer: Prefer runs on this hardware; a step that never ran on it falls back to runs anywhere.
            min_samples: Fewest runs a rate is taken from.
            params_by_type: Options the rates are for; runs that used another model (`ENGINE_OPTIONS`) don't count.
        """
        asked = params_by_type or {}

        def is_same_engine(step: EnrichmentType, option: str) -> ColumnElement[bool]:
            def as_stored(value: str | bool | None) -> str:
                return str(value).lower() if isinstance(value, bool) else str(value)

            ran_with = func.coalesce(EnrichmentRunTable.params[option].astext, as_stored(engine_option(step)))
            return or_(
                EnrichmentRunTable.enrichment_type != step.value,
                ran_with == as_stored(engine_option(step, asked.get(step))),
            )

        per_unit = EnrichmentRunTable.duration_seconds / func.nullif(EnrichmentRunTable.unit_count, 0)
        per_text_byte = EnrichmentRunTable.duration_seconds / func.nullif(EnrichmentRunTable.text_bytes, 0)
        is_here = func.coalesce(EnrichmentRunTable.computer == computer, False)
        same_work = (EnrichmentRunTable.enrichment_type, EnrichmentRunTable.device, EnrichmentRunTable.unit)
        ran_here = func.bool_or(is_here).over(partition_by=same_work)
        work = func.coalesce(EnrichmentRunTable.text_bytes, EnrichmentRunTable.unit_count)
        most_work = func.max(work).over(partition_by=(*same_work, is_here))
        timed = (
            select(
                EnrichmentRunTable.enrichment_type,
                EnrichmentRunTable.device,
                EnrichmentRunTable.unit,
                EnrichmentRunTable.startup_seconds,
                per_unit.label("per_unit"),
                per_text_byte.label("per_text_byte"),
                is_here.label("is_here"),
                ran_here.label("ran_here"),
                (work >= most_work * _LARGE_ENOUGH).label("is_large_enough"),
            )
            .where(
                EnrichmentRunTable.status == "completed",
                EnrichmentRunTable.unit_count > 0,
                EnrichmentRunTable.duration_seconds.is_not(None),
                *(is_same_engine(step, option) for step, option in ENGINE_OPTIONS.items()),
            )
            .subquery()
        )
        is_large = timed.c.is_large_enough
        stmt = (
            select(
                timed.c.enrichment_type,
                timed.c.device,
                timed.c.unit,
                func.percentile_cont(0.5).within_group(timed.c.per_unit).filter(is_large),
                func.percentile_cont(0.25).within_group(timed.c.per_unit).filter(is_large),
                func.percentile_cont(0.75).within_group(timed.c.per_unit).filter(is_large),
                func.percentile_cont(0.5).within_group(timed.c.per_text_byte).filter(is_large),
                func.percentile_cont(0.5).within_group(timed.c.startup_seconds),
                timed.c.ran_here,
                func.count().filter(is_large),
            )
            .where(or_(timed.c.is_here, ~timed.c.ran_here))
            .group_by(timed.c.enrichment_type, timed.c.device, timed.c.unit, timed.c.ran_here)
        )

        rates: dict[tuple[EnrichmentType, RunDevice], RateStat] = {}
        for enrichment_type, device, unit, p50, p25, p75, text_p50, startup, is_this_computer, n in (
            await self.session.execute(stmt)
        ).all():
            if n < min_samples or p50 is None:
                continue
            try:
                etype = EnrichmentType(enrichment_type)
                rdev = RunDevice(device)
            except ValueError:
                continue
            if unit != work_unit(etype, asked.get(etype)):
                continue
            rates[(etype, rdev)] = RateStat(
                enrichment_type=etype,
                device=rdev,
                seconds_per_unit=float(p50),
                low_per_unit=float(p25 if p25 is not None else p50),
                high_per_unit=float(p75 if p75 is not None else p50),
                seconds_per_text_byte=float(text_p50) if text_p50 is not None else None,
                startup_seconds=float(startup or 0),
                is_this_computer=is_this_computer or computer is None,
                sample_size=int(n),
            )
        return rates

    async def get_live_paces(self, dataset_id: str) -> dict[EnrichmentType, float]:
        """Seconds per file of the analytics at work on this dataset now, from what each did since it (re)started."""
        elapsed = func.extract("epoch", func.now() - EnrichmentRunTable.date_started)
        rows = await self.session.execute(
            select(EnrichmentTable.enrichment_type, elapsed / func.count())
            .join(
                EnrichmentRunTable,
                and_(
                    EnrichmentTable.run_id == EnrichmentRunTable.id,
                    EnrichmentTable.date_updated >= EnrichmentRunTable.date_started,
                ),
            )
            .where(
                EnrichmentRunTable.dataset_id == dataset_id,
                EnrichmentRunTable.status == RunStatus.RUNNING.value,
                EnrichmentTable.status.in_([ProcessingStatus.COMPLETED, ProcessingStatus.SKIPPED]),
                elapsed >= _PACE_AFTER_SECONDS,
            )
            .group_by(EnrichmentTable.enrichment_type, EnrichmentRunTable.id)
        )
        return {EnrichmentType(step): float(pace) for step, pace in rows.all()}

    async def get_sweep_backlogs(self, dataset_id: str) -> dict[EnrichmentType, SweepBacklog]:
        """What each of the `SWEEP_STEPS` has to go through in this dataset, and whether any came after its last run."""
        rows = await self.session.execute(
            _SWEEP_BACKLOGS,
            {"dataset_id": dataset_id, "tables": files_to_read(EnrichmentType.TABLE_EXTRACTION).filetypes},
        )
        return {EnrichmentType(row.step): SweepBacklog(count=row.total, is_new=row.is_new) for row in rows}

    async def list_recent(self, *, limit: int = 50) -> list[EnrichmentRunTable]:
        """Most recent runs first -- for `cipher rates` / an ops view."""
        stmt = (
            select(EnrichmentRunTable)
            .where(EnrichmentRunTable.status.not_in(_NOT_STARTED))
            .order_by(EnrichmentRunTable.date_started.desc())
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def latest_for_dataset(
        self, *, dataset_id: str, enrichment_types: list[EnrichmentType]
    ) -> dict[EnrichmentType, EnrichmentRunTable]:
        """The most recent run of each of these analytics against a dataset."""
        stmt = (
            select(EnrichmentRunTable)
            .where(
                EnrichmentRunTable.dataset_id == dataset_id,
                EnrichmentRunTable.enrichment_type.in_([t.value for t in enrichment_types]),
                EnrichmentRunTable.status.not_in(_NOT_STARTED),
            )
            .order_by(EnrichmentRunTable.enrichment_type, EnrichmentRunTable.date_started.desc())
            .distinct(EnrichmentRunTable.enrichment_type)
        )
        return {EnrichmentType(row.enrichment_type): row for row in (await self.session.execute(stmt)).scalars()}

    async def filetypes_read(
        self, *, dataset_id: str, group_of: Mapping[str, str], include_queued: bool = False
    ) -> dict[EnrichmentType, FiletypeSelection]:
        """The files a dataset's runs of each analytic were set to read, all its runs together.

        Args:
            dataset_id: The dataset.
            group_of: Each known filetype's group.
            include_queued: Count runs that haven't started yet too.
        """
        stmt = select(EnrichmentRunTable.enrichment_type, EnrichmentRunTable.params).where(
            EnrichmentRunTable.dataset_id == dataset_id,
            EnrichmentRunTable.enrichment_type.in_([step.value for step in EnrichmentType]),
        )
        if not include_queued:
            stmt = stmt.where(EnrichmentRunTable.status.not_in(_NOT_STARTED))
        found: dict[EnrichmentType, FiletypeSelection] = {}
        for name, params in (await self.session.execute(stmt.distinct())).tuples():
            step = EnrichmentType(name)
            # A run started from a terminal stores other settings too, in snake case.
            options = ANALYTIC_PARAM_MODELS[step].model_fields if step in ANALYTIC_PARAM_MODELS else {}
            stored = {key: params.get(key, params.get(to_camel(key))) for key in LIST_OPTIONS if key in options}
            files = {key: value for key, value in stored.items() if value is not None}
            read = files_to_read(step, files)
            found[step] = found[step].joined_with(read, group_of=group_of) if step in found else read
        return found

    async def set_progress(self, run_id: str, progress: dict) -> None:
        """Replace a running run's per-step progress."""
        row = await self.session.get(EnrichmentRunTable, run_id)
        if row is not None:
            row.progress = progress
            await self.session.flush()

    async def pending_run(self, *, dataset_id: str, enrichment_type: str) -> EnrichmentRunTable | None:
        """A queued or running step of this type on the dataset, if any (the newest)."""
        stmt = (
            select(EnrichmentRunTable)
            .where(
                EnrichmentRunTable.dataset_id == dataset_id,
                EnrichmentRunTable.enrichment_type == enrichment_type,
                EnrichmentRunTable.status.in_([RunStatus.QUEUED.value, RunStatus.RUNNING.value]),
            )
            .order_by(EnrichmentRunTable.date_created.desc())
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar()

    async def latest_run(
        self, *, dataset_id: str, enrichment_type: str, status: str | None = None
    ) -> EnrichmentRunTable | None:
        """The most recent run of one analytic (or sweep) on a dataset, optionally only with this status."""
        stmt = select(EnrichmentRunTable).where(
            EnrichmentRunTable.dataset_id == dataset_id,
            EnrichmentRunTable.enrichment_type == enrichment_type,
            EnrichmentRunTable.status.not_in(_NOT_STARTED),
        )
        if status:
            stmt = stmt.where(EnrichmentRunTable.status == status)
        return (await self.session.execute(stmt.order_by(EnrichmentRunTable.date_started.desc()).limit(1))).scalar()

    # -- run plans -------------------------------------------------------------------------

    async def create_plan(
        self,
        *,
        dataset_id: str,
        steps: list[dict],
        note: str | None,
        queued_by: str | None,
        approved_on: dict,
        filetype_selection: FiletypeSelection | None = None,
    ) -> str:
        """Queue one row per step, all sharing a new `plan_id`.

        Args:
            dataset_id: The dataset.
            steps: Per step: `step_type`, `parameters`, `pool`, `services`, `depends_on`, `position`.
            note: Why.
            queued_by: The admin who queued it (none: from a terminal).
            approved_on: Code version it was queued on.
            filetype_selection: The files every step was limited to (already applied to its parameters).
        """
        plan_id = str(uuid4())
        now = datetime.now(UTC)
        for step in steps:
            self.session.add(
                EnrichmentRunTable(
                    plan_id=plan_id,
                    enrichment_type=step["step_type"],
                    dataset_id=dataset_id,
                    params=step["parameters"],
                    pool=step["pool"],
                    services=step["services"],
                    depends_on=step["depends_on"],
                    position=step["position"],
                    status=RunStatus.QUEUED.value,
                    filetype_selection=filetype_selection.model_dump() if filetype_selection else None,
                    note=note,
                    requested_by=queued_by,
                    approved_by=queued_by,
                    date_approved=now,
                    code_version={"approved": approved_on},
                    date_created=now,
                    date_started=now,
                )
            )
        await self.session.flush()
        return plan_id

    async def plan_rows(self, plan_id: str) -> list[EnrichmentRunTable]:
        """Every row of one plan, in step order (re-runs after the row they repeat)."""
        rows = await self.session.execute(
            select(EnrichmentRunTable)
            .where(EnrichmentRunTable.plan_id == plan_id)
            .order_by(EnrichmentRunTable.position, EnrichmentRunTable.date_created)
        )
        return list(rows.scalars())

    async def latest_plan_noted(self, note: str) -> list[EnrichmentRunTable]:
        """The steps of the newest plan queued with this note, in order; empty when there is none."""
        stmt = (
            select(EnrichmentRunTable.plan_id)
            .where(EnrichmentRunTable.note == note, EnrichmentRunTable.plan_id.is_not(None))
            .order_by(EnrichmentRunTable.date_created.desc())
            .limit(1)
        )
        plan_id = (await self.session.execute(stmt)).scalar()
        return await self.plan_rows(plan_id) if plan_id else []

    async def dataset_staged_from(self, uri: str) -> str | None:
        """The dataset that still exists and was last staged from this folder."""
        stmt = (
            select(EnrichmentRunTable.dataset_id)
            .where(
                EnrichmentRunTable.enrichment_type == STAGING_RUN,
                EnrichmentRunTable.params["uri"].astext == uri,
                EnrichmentRunTable.dataset_id.is_not(None),
            )
            .order_by(EnrichmentRunTable.date_created.desc())
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar()

    async def latest_staging(self, *, dataset_id: str) -> StagingParams | None:
        """What a dataset was last staged from, and how."""
        stmt = (
            select(EnrichmentRunTable.params)
            .where(EnrichmentRunTable.enrichment_type == STAGING_RUN, EnrichmentRunTable.dataset_id == dataset_id)
            .order_by(EnrichmentRunTable.date_created.desc())
            .limit(1)
        )
        params = (await self.session.execute(stmt)).scalar()
        return StagingParams.model_validate(params) if params else None

    async def dataset_ids_noted(self, note: str) -> list[str]:
        """Datasets that still exist and had a plan queued with this note."""
        stmt = select(EnrichmentRunTable.dataset_id).where(
            EnrichmentRunTable.note == note, EnrichmentRunTable.dataset_id.is_not(None)
        )
        return [found for found in (await self.session.execute(stmt.distinct())).scalars() if found]

    async def is_timed(self, *, computer: str, note: str) -> bool:
        """Whether a plan with this note ran to its end on this hardware (one stopped part-way doesn't count)."""

        def any_step(condition: ColumnElement[bool]) -> ColumnElement[bool]:
            return func.coalesce(func.bool_or(condition), False)

        run = EnrichmentRunTable
        stmt = (
            select(run.plan_id)
            .where(run.note == note, run.plan_id.is_not(None))
            .group_by(run.plan_id)
            .having(
                any_step(run.computer == computer),
                any_step((run.status == RunStatus.COMPLETED.value) & (run.enrichment_type != STAGING_RUN)),
                ~any_step(run.status.not_in([status.value for status in FINISHED])),
                # Steps behind a failed one are cancelled when the plan ends.
                or_(~any_step(run.status == RunStatus.CANCELLED.value), any_step(run.status == RunStatus.FAILED.value)),
            )
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar() is not None

    async def has_results(self, *, except_note: str) -> bool:
        """Whether an analytic has finished on any dataset, plans with this note aside."""
        run = EnrichmentRunTable
        stmt = select(run.id).where(
            run.dataset_id.is_not(None),
            run.status == RunStatus.COMPLETED.value,
            run.enrichment_type.not_in(STAGING_STEPS),
            run.note.is_distinct_from(except_note),
        )
        return (await self.session.execute(stmt.limit(1))).scalar() is not None

    async def list_plan_rows(
        self,
        *,
        dataset_ids: list[str] | None = None,
        statuses: list[RunStatus] | None = None,
        limit: int = 50,
    ) -> list[EnrichmentRunTable]:
        """Rows of the most recent plans matching the filters (whole plans, never partial).

        Args:
            dataset_ids: Plans on these datasets (`None` = any).
            statuses: Plans with at least one row in one of these statuses.
            limit: Most plans returned.
        """
        conditions = [EnrichmentRunTable.plan_id.is_not(None)]
        if dataset_ids is not None:
            conditions.append(EnrichmentRunTable.dataset_id.in_(dataset_ids))
        if statuses:
            conditions.append(EnrichmentRunTable.status.in_([status.value for status in statuses]))
        latest = (
            select(EnrichmentRunTable.plan_id, func.max(EnrichmentRunTable.date_created).label("date_created"))
            .where(*conditions)
            .group_by(EnrichmentRunTable.plan_id)
            .order_by(func.max(EnrichmentRunTable.date_created).desc())
            .limit(limit)
            .subquery()
        )
        rows = await self.session.execute(
            select(EnrichmentRunTable)
            .join(latest, latest.c.plan_id == EnrichmentRunTable.plan_id)
            .order_by(
                latest.c.date_created.desc(),
                EnrichmentRunTable.plan_id,
                EnrichmentRunTable.position,
                EnrichmentRunTable.date_created,
            )
        )
        return list(rows.scalars())

    async def cancel(self, *, plan_id: str | None = None, run_id: str | None = None) -> int:
        """Cancel a plan or one step: waiting rows end `cancelled`, running ones go `cancelling` for their worker."""
        scope = EnrichmentRunTable.plan_id == plan_id if plan_id else EnrichmentRunTable.id == run_id
        now = datetime.now(UTC)
        waiting = await self.session.execute(
            update(EnrichmentRunTable)
            .where(scope, EnrichmentRunTable.status.in_(_NOT_STARTED))
            .values(status=RunStatus.CANCELLED.value, date_completed=now)
        )
        running = await self.session.execute(
            update(EnrichmentRunTable)
            .where(scope, EnrichmentRunTable.status == RunStatus.RUNNING.value)
            .values(status=RunStatus.CANCELLING.value)
        )
        dependents = await self._cancel_dependents(run_id) if run_id else 0
        return affected_rows(waiting) + affected_rows(running) + dependents

    async def _cancel_dependents(self, run_id: str) -> int:
        """Cancel the queued steps of the same plan that can't run (directly or not) without this one."""
        row = await self.session.get(EnrichmentRunTable, run_id)
        if row is None or row.plan_id is None:
            return 0
        rows = await self.plan_rows(row.plan_id)
        gone, dependents = {row.enrichment_type}, []
        while newly := [
            step
            for step in rows
            if step.status == RunStatus.QUEUED.value
            and step not in dependents
            and gone & set(step.depends_on or []) & required_steps(step.enrichment_type)
        ]:
            dependents += newly
            gone |= {step.enrichment_type for step in newly}
        for step in dependents:
            step.status = RunStatus.CANCELLED.value
            step.date_completed = datetime.now(UTC)
        await self.session.flush()
        return len(dependents)

    async def requeue(
        self, *, run_id: str | None = None, plan_id: str | None = None, queued_by: str, approved_on: dict
    ) -> int:
        """Queue a finished step again in place, or every step of a plan that ended without completing.

        Their undone files are still pending, so each goes on where it left off. With a plan, the completed steps that
        come after those run again too: they went ahead without what those had to find.
        """
        now = datetime.now(UTC)
        scope = EnrichmentRunTable.id == run_id
        if plan_id:
            newest = {row.enrichment_type: row for row in sorted(await self.plan_rows(plan_id), key=_created)}
            unfinished = {status.value for status in FINISHED - {RunStatus.COMPLETED}}
            again = {step for step, row in newest.items() if row.status in unfinished}
            while later := {
                step for step, row in newest.items() if step not in again and again & set(row.depends_on or [])
            }:
                again |= later
            scope = EnrichmentRunTable.id.in_([newest[step].id for step in again])
        result = await self.session.execute(
            update(EnrichmentRunTable)
            .where(
                scope,
                EnrichmentRunTable.plan_id.is_not(None),
                EnrichmentRunTable.status.in_([status.value for status in FINISHED]),
            )
            .values(
                status=RunStatus.QUEUED.value,
                worker=None,
                process=None,
                error_message=None,
                progress=None,
                findings=None,
                unit_count=0,
                duration_seconds=None,
                date_completed=None,
                date_heartbeat=None,
                date_created=now,
                date_started=now,
                approved_by=queued_by,
                date_approved=now,
                code_version={"approved": approved_on},
            )
        )
        return affected_rows(result)

    async def claim_next(
        self,
        *,
        pool: str,
        worker: str,
        caps: dict[str, int],
        ran_on: dict,
        is_strict_version: bool = False,
        max_hosts_per_step: int = 4,
        is_gpu_shared: bool = False,
    ) -> EnrichmentRunTable | None:
        """Claim the next runnable step for this pool, else join a running per-file step that still has work.

        Lost runs (no fresh heartbeat) are recovered first. Dependencies, service caps and
        one-at-a-time-per-dataset steps are checked under one advisory lock.

        Args:
            pool: `cpu` or `gpu`.
            worker: `host:pid` of the claimer.
            caps: Most steps per service at once (missing services cap at 1).
            ran_on: This host's code version.
            is_strict_version: Refuse steps approved on another commit.
            max_hosts_per_step: Most hosts sharing one per-file step.
            is_gpu_shared: The local LLM is on the pipeline's GPU, so steps needing one wait for the other.
        """
        await self.session.execute(text(_CLAIM_LOCK))
        await self.close_interrupted_runs()
        params = {
            "pool": pool,
            "caps": json.dumps(caps),
            "strict": is_strict_version,
            "sha": ran_on.get("sha"),
            "dataset_wide": sorted(DATASET_WIDE_STEPS),
            "gpu_shared": is_gpu_shared,
            "ready": await self._ready_ids(),
        }
        now = datetime.now(UTC)
        run_id = (await self.session.execute(text(_NEXT_QUEUED), params)).scalar()
        if run_id is not None:
            row = await self.session.get_one(EnrichmentRunTable, run_id)
            row.status = RunStatus.RUNNING.value
            row.worker = worker
            row.date_started = now
            row.date_heartbeat = now
            row.error_message = None
            row.code_version = {**(row.code_version or {}), "ran": ran_on}
            await self.session.flush()
            return row
        host = worker.split(":", 1)[0]
        joined_id = (
            await self.session.execute(text(_JOINABLE), {**params, "host": host, "max_hosts": max_hosts_per_step})
        ).scalar()
        if joined_id is None:
            await self.session.flush()
            return None
        source = await self.session.get_one(EnrichmentRunTable, joined_id)
        row = EnrichmentRunTable(
            plan_id=source.plan_id,
            enrichment_type=source.enrichment_type,
            dataset_id=source.dataset_id,
            params=source.params,
            pool=source.pool,
            services=source.services,
            depends_on=source.depends_on,
            position=source.position,
            status=RunStatus.RUNNING.value,
            note=source.note,
            requested_by=source.requested_by,
            approved_by=source.approved_by,
            date_approved=source.date_approved,
            code_version={"approved": (source.code_version or {}).get("approved"), "ran": ran_on},
            worker=worker,
            date_created=now,
            date_started=now,
            date_heartbeat=now,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def _ready_ids(self) -> list[str]:
        """The queued steps that wait for nothing any more, in every plan."""
        run = EnrichmentRunTable
        waiting = select(run.plan_id).where(run.status == RunStatus.QUEUED.value, run.plan_id.is_not(None))
        rows = await self.session.execute(
            select(run.id, run.plan_id, run.enrichment_type, run.status, run.depends_on).where(run.plan_id.in_(waiting))
        )
        plans = defaultdict(list)
        for row in rows:
            plans[row.plan_id].append(row)
        ready = []
        for steps in plans.values():
            can_start = plan_outlook(steps).ready
            ready += [
                row.id for row in steps if row.status == RunStatus.QUEUED.value and row.enrichment_type in can_start
            ]
        return ready

    async def set_process(self, run_id: str, process: dict) -> None:
        """Record where a step's process runs: `{host, worker_pid, pid, log}`."""
        await self.session.execute(
            update(EnrichmentRunTable).where(EnrichmentRunTable.id == run_id).values(process=process)
        )

    async def live_steps(self, *, host: str | None = None) -> list[EnrichmentRunTable]:
        """Plan steps queued or running, oldest first; `host` limits to steps running there."""
        stmt = select(EnrichmentRunTable).where(
            EnrichmentRunTable.plan_id.is_not(None),
            EnrichmentRunTable.status.in_([RunStatus.QUEUED.value, *_LIVE]),
        )
        if host:
            stmt = stmt.where(EnrichmentRunTable.process["host"].astext == host)
        return list((await self.session.execute(stmt.order_by(EnrichmentRunTable.date_created))).scalars())

    async def is_processing(self) -> bool:
        """Whether any step is running, on any dataset."""
        live = select(EnrichmentRunTable.id).where(EnrichmentRunTable.status.in_(_LIVE))
        return bool((await self.session.execute(select(live.exists()))).scalar())

    async def finish_step(
        self, run_id: str, *, exit_code: int, error_message: str | None, log_tail: str | None = None
    ) -> None:
        """Close a step its command left open (commands without `record_run`, or a crash), from the exit code.

        The final `log_tail` is kept either way, also when the command already closed its own row.
        """
        row = await self.session.get(EnrichmentRunTable, run_id)
        if row is None:
            return
        if log_tail is not None:
            row.log_tail = log_tail
            await self.session.flush()
        if row.status not in _LIVE:
            return
        if row.status == RunStatus.CANCELLING.value:
            status = RunStatus.CANCELLED.value
        else:
            status = RunStatus.COMPLETED.value if exit_code == 0 else RunStatus.FAILED.value
        await self.finish_run(
            run_id, unit_count=row.unit_count, status=status, error_message=None if exit_code == 0 else error_message
        )
