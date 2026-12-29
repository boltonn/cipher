"""Run plans: steps an admin queues for `cipher worker` (docs/pipeline.md).

Anyone with access to a dataset sees its plans (the pipeline shows queued / running / done);
only admins queue, cancel or re-run. Users ask for work through GitHub issues
(`POST /datasets/requests…`). Who queued it comes from the session.
"""

import shlex
from itertools import groupby
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from cipher.api.deps.access import DatasetAccessDep
from cipher.api.deps.authentication import AdminUserDep
from cipher.api.deps.datastores import DatasetRepositoryDep, UserRepositoryDep
from cipher.api.deps.postgres import EnrichmentRunRepositoryDep
from cipher.api.services.filetype_selection import check_filetype_selections, registry_groups
from cipher.schemas.ingestion.enrichment import EnrichmentType
from cipher.schemas.ingestion.run_plan import (
    CodeVersion,
    PlanRun,
    RunPlan,
    RunPlanCreate,
    RunStatus,
    StepProcess,
    plan_status,
    plan_step_rows,
    required_steps,
    step_command,
    step_files,
    with_files,
)
from cipher.utils.version import code_version

router = APIRouter(prefix="/runs", tags=["runs"])


def _to_run(row) -> PlanRun:
    versions = row.code_version or {}
    ran = versions.get("ran")
    approved_sha = (versions.get("approved") or {}).get("sha")
    is_waiting = row.status == RunStatus.QUEUED
    return PlanRun(
        id=row.id,
        step_type=row.enrichment_type,
        command=shlex.join(["cipher", *step_command(row.enrichment_type, row.params, dataset_id=row.dataset_id)]),
        status=RunStatus(row.status),
        position=row.position,
        pool=row.pool or "cpu",
        services=row.services or [],
        depends_on=row.depends_on or [],
        requires=[step for step in row.depends_on or [] if step in required_steps(row.enrichment_type)],
        parameters=row.params or {},
        worker=row.worker,
        process=StepProcess(**row.process) if row.process else None,
        unit=row.unit,
        unit_count=row.unit_count,
        progress=row.progress,
        findings=row.findings,
        error_message=row.error_message,
        log_tail=row.log_tail,
        date_heartbeat=row.date_heartbeat,
        date_started=None if is_waiting else row.date_started,
        date_completed=row.date_completed,
        duration_seconds=row.duration_seconds,
        startup_seconds=row.startup_seconds,
        ran_on=CodeVersion(**ran) if ran else None,
        is_version_mismatch=bool(ran and approved_sha and ran.get("sha") != approved_sha),
    )


async def _to_plans(rows, *, users: UserRepositoryDep) -> list[RunPlan]:
    names: dict[str, str | None] = {}
    plans = []
    for plan_id, group in groupby(rows, key=lambda row: row.plan_id):
        steps = list(group)
        first = steps[0]
        if first.requested_by and first.requested_by not in names:
            user = await users.get_by_id(first.requested_by)
            names[first.requested_by] = user.name if user else None
        approved = (first.code_version or {}).get("approved")
        plans.append(
            RunPlan(
                plan_id=plan_id,
                dataset_id=first.dataset_id,
                status=plan_status([RunStatus(step.status) for step in steps]),
                note=first.note,
                filetype_selection=first.filetype_selection,
                queued_by_name=names.get(first.requested_by) if first.requested_by else None,
                approved_on=CodeVersion(**approved) if approved else None,
                date_created=min(step.date_created for step in steps),
                date_approved=first.date_approved,
                steps=[_to_run(step) for step in steps],
            )
        )
    return plans


@router.post("/plans", summary="Admin: queue steps on a dataset", response_model=RunPlan)
async def create_plan(
    plan: RunPlanCreate,
    admin: AdminUserDep,
    runs: EnrichmentRunRepositoryDep,
    datasets: DatasetRepositoryDep,
    users: UserRepositoryDep,
) -> RunPlan:
    """Queue the steps for the workers, in pipeline order, each waiting for the planned steps it needs.

    A step reads no file that the plan's filter, or the steps it builds on (now or on earlier runs), leave out.
    """
    if await datasets.get_dataset_by_id(dataset_id=plan.dataset_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Dataset not found: {plan.dataset_id}")
    check_filetype_selections(
        ((step.step_type, step.parameters) for step in plan.steps), plan_selection=plan.filetype_selection
    )
    group_of = registry_groups()
    reads = step_files(
        {EnrichmentType(step.step_type): step.parameters for step in plan.steps if step.step_type in EnrichmentType},
        group_of=group_of,
        plan_selection=plan.filetype_selection,
        read_before=await runs.filetypes_read(dataset_id=plan.dataset_id, group_of=group_of, include_queued=True),
    )
    if idle := [step.value for step, files in reads.items() if files.selection is None]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Every file they could read is left out: {', '.join(idle)}",
        )
    for step in plan.steps:
        if step.step_type in EnrichmentType and (left := reads[EnrichmentType(step.step_type)].selection):
            step.parameters = with_files(step.step_type, step.parameters, left)
    plan_id = await runs.create_plan(
        dataset_id=plan.dataset_id,
        filetype_selection=plan.filetype_selection,
        steps=plan_step_rows(plan.steps),
        note=plan.note,
        queued_by=admin.id,
        approved_on=code_version(),
    )
    return (await _to_plans(await runs.plan_rows(plan_id), users=users))[0]


@router.get("/plans", summary="Recent plans on a dataset", response_model=list[RunPlan])
async def list_plans(
    access: DatasetAccessDep,
    runs: EnrichmentRunRepositoryDep,
    users: UserRepositoryDep,
    dataset_id: Annotated[str, Query(alias="datasetId")],
    plan_status_filter: Annotated[list[RunStatus] | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
) -> list[RunPlan]:
    """Newest first: what is queued, running, or recently finished on the dataset."""
    access.require(dataset_id)
    rows = await runs.list_plan_rows(dataset_ids=[dataset_id], statuses=plan_status_filter, limit=limit)
    return await _to_plans(rows, users=users)


@router.post("/plans/{plan_id}/cancel", summary="Admin: cancel a plan", status_code=204, dependencies=[AdminUserDep])
async def cancel_plan(plan_id: str, runs: EnrichmentRunRepositoryDep) -> None:
    """Queued steps end `cancelled`; running ones are stopped by their worker (files done so far are kept)."""
    if not await runs.cancel(plan_id=plan_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Nothing in that plan is queued or running")


@router.post("/plans/{plan_id}/requeue", summary="Admin: resume a plan", status_code=204)
async def requeue_plan(plan_id: str, admin: AdminUserDep, runs: EnrichmentRunRepositoryDep) -> None:
    """Queue its cancelled, stopped and failed steps again in place; each goes on with its undone files."""
    if not await runs.requeue(plan_id=plan_id, queued_by=admin.id, approved_on=code_version()):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Nothing in that plan is left to resume")


@router.post("/{run_id}/cancel", summary="Admin: cancel or stop one step", status_code=204, dependencies=[AdminUserDep])
async def cancel_run(run_id: str, runs: EnrichmentRunRepositoryDep) -> None:
    """A queued step ends `cancelled`; a running one is stopped by its worker (files done so far are kept)."""
    if not await runs.cancel(run_id=run_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That step isn't queued or running")


@router.post("/{run_id}/requeue", summary="Admin: run a finished step again", status_code=204)
async def requeue_run(run_id: str, admin: AdminUserDep, runs: EnrichmentRunRepositoryDep) -> None:
    """Queue it again in place; its undone files are still pending."""
    if not await runs.requeue(run_id=run_id, queued_by=admin.id, approved_on=code_version()):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only a finished step can run again")
