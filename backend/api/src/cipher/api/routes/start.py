"""The guided start, for a machine whose data drives are plugged into it (`DRIVES_DIR`).

What it sets up is an ordinary dataset; its analytics are queued with `POST /runs/plans`.
"""

import asyncio
from functools import partial
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from cipher.api.deps.access import invalidate_access
from cipher.api.deps.authentication import AdminUserDep
from cipher.api.deps.connections import RequestTransactionDep
from cipher.api.deps.datastores import DatasetRepositoryDep, UserRepositoryDep
from cipher.api.deps.postgres import EnrichmentRunRepositoryDep
from cipher.api.services.start import (
    drive_folder,
    list_drive_folder,
    start_check,
    start_status,
    stop_check,
    summarize_drive_folder,
)
from cipher.schemas._base.exceptions import EntityAlreadyExistsError
from cipher.schemas.ingestion.dataset import Dataset, DatasetCreate
from cipher.schemas.ingestion.run_plan import STAGING_RUN, PlanStep, plan_step_rows
from cipher.schemas.ingestion.start import STAGING_STEPS, DriveListing, DriveSummary, StartRequest, StartStatus
from cipher.utils.version import code_version

router = APIRouter(prefix="/start", tags=["start"], dependencies=[AdminUserDep])


@router.get("/status", summary="Admin: is this computer ready", response_model=StartStatus)
async def get_status(runs: EnrichmentRunRepositoryDep) -> StartStatus:
    """The computer, whether it has been timed, and how its latest check is going."""
    return await start_status(runs)


@router.get("/folders", summary="Admin: browse the plugged-in drives", response_model=DriveListing)
async def get_folder(
    path: Annotated[str | None, Query(description="Folder to list; the drives themselves when omitted")] = None,
) -> DriveListing:
    """The folders and files in one folder."""
    return await asyncio.to_thread(list_drive_folder, path)


@router.get("/summary", summary="Admin: count what a folder holds", response_model=DriveSummary)
async def get_summary(
    path: Annotated[str, Query(description="Folder to count, with everything below it")],
    runs: EnrichmentRunRepositoryDep,
) -> DriveSummary:
    """How many files of which kinds, by name and size only; a very large folder is counted in part."""
    summary = await asyncio.to_thread(summarize_drive_folder, path)
    summary.dataset_id = await runs.dataset_staged_from(str(drive_folder(path)))
    return summary


@router.post("/computer-check", summary="Admin: time this computer", status_code=status.HTTP_202_ACCEPTED)
async def post_check(runs: EnrichmentRunRepositoryDep) -> None:
    """Run every step over the sample files in the background; follow it with `GET /start/status`."""
    await start_check(runs)


@router.delete("/computer-check", summary="Admin: stop timing", status_code=status.HTTP_204_NO_CONTENT)
async def delete_check() -> None:
    """Stop the running check; steps already timed keep their timings."""
    await stop_check()


@router.post("", summary="Admin: begin a dataset from a drive folder", response_model=Dataset)
async def post_start(
    request: StartRequest,
    user: AdminUserDep,
    datasets: DatasetRepositoryDep,
    users: UserRepositoryDep,
    runs: EnrichmentRunRepositoryDep,
    transaction: RequestTransactionDep,
) -> Dataset:
    """Create the dataset, make you its first member, and queue staging its files.

    That lists them, works out what each is and opens archives, so the ones inside count too. Large files no analytic
    reads are left for the `remaining_files` step, queued with the analytics.
    """
    folder = drive_folder(request.path)
    if not await asyncio.to_thread(folder.is_dir):
        raise HTTPException(status_code=404, detail="Can't open that folder. Is the drive still plugged in?")
    if await datasets.get_by_name(request.name) is not None:
        raise EntityAlreadyExistsError("Dataset", "name", request.name)
    created = await datasets.add_dataset(DatasetCreate(name=request.name))
    await users.grant_dataset_access(user_id=user.id, dataset_ids=[created.id])
    transaction.after_commit(partial(invalidate_access, user_id=user.id))
    staging = {"uri": str(folder), "leave_large": True}
    await runs.create_plan(
        dataset_id=created.id,
        steps=plan_step_rows(
            [PlanStep(step_type=step, parameters=staging if step == STAGING_RUN else {}) for step in STAGING_STEPS]
        ),
        note="Guided start",
        queued_by=user.id,
        approved_on=code_version(),
    )
    return created
