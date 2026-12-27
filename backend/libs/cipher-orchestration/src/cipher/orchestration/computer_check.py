"""Time every step on this computer with the sample files, so its first real dataset already has estimates.

Every computer reads the same files, so their timings compare. They are a dataset like any other, run by
`cipher worker`; only the timings stay when it is done.
"""

import asyncio
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import delete, select

from cipher.datastores.postgres.repositories import (
    PostgresDatasetRepository,
    PostgresEnrichmentRepository,
    PostgresEnrichmentRunRepository,
)
from cipher.datastores.postgres.repositories.chunk_retrieval import PostgresChunkRetrievalRepository
from cipher.datastores.postgres.tables.contact import ContactTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.orchestration.ingest import create_dataset
from cipher.orchestration.sample_files import write_sample_files
from cipher.orchestration.settings import settings
from cipher.schemas.ingestion.enrichment import EnrichmentType
from cipher.schemas.ingestion.run_plan import (
    LIVE,
    STAGING_RUN,
    PlanStep,
    RunService,
    RunStatus,
    plan_step_rows,
    step_requirements,
)
from cipher.schemas.ingestion.start import COMPUTER_CHECK_NOTE
from cipher.utils.models import ModelFile, model_path
from cipher.utils.uri import is_local, to_uri
from cipher.utils.version import code_version

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from cipher.datastores.postgres.tables.enrichment_run import EnrichmentRunTable

POLL_SECONDS = 2


def steps_to_time(*, with_llm: bool) -> list[str]:
    """The steps the sample files give work to, in the order they run, less the ones whose model isn't set up here."""
    models = {
        EnrichmentType.TEXT_EMBEDDING: settings.text_embedding_model_dir,
        EnrichmentType.IMAGE_EMBEDDING: settings.image_embedding_model_dir,
        EnrichmentType.FACE_DETECTION: settings.face_model_dir,
        EnrichmentType.ENTITY_EXTRACTION: settings.nerd_model_dir,
        EnrichmentType.PLATE_DETECTION: model_path(ModelFile.PLATES),
    }
    steps = [
        EnrichmentType.ARCHIVE_EXTRACTION,
        EnrichmentType.TEXT_EXTRACTION,
        EnrichmentType.IMAGE_EXTRACTION,
        EnrichmentType.IMAGE_EMBEDDING,
        EnrichmentType.OCR,
        EnrichmentType.TEXT_EMBEDDING,
        EnrichmentType.EXIF_LOCATION,
        EnrichmentType.FACE_DETECTION,
        EnrichmentType.PLATE_DETECTION,
        EnrichmentType.IDENTITY_DOCUMENT,
        EnrichmentType.CONTACT_EXTRACTION,
        EnrichmentType.SELECTOR_EXTRACTION,
        EnrichmentType.ENTITY_EXTRACTION,
        EnrichmentType.SIGNATURE_EXTRACTION,
        EnrichmentType.TEXT_SUMMARIZATION,
        EnrichmentType.LANGUAGE_DETECTION,
        EnrichmentType.TRANSLATION,
    ]
    return [
        step.value
        for step in steps
        if (step not in models or models[step])
        and (with_llm or RunService.LLM not in step_requirements(step.value, {}).services)
    ]


def is_plan_over(rows: "list[EnrichmentRunTable]") -> bool:
    """Whether nothing is running and whatever is still queued waits on a step that didn't complete."""
    status = {row.enrichment_type: row.status for row in rows}
    if any(value in {live.value for live in LIVE} for value in status.values()):
        return False
    waits = {row.enrichment_type: row.depends_on or [] for row in rows}

    def can_run(step: str) -> bool:
        if status[step] != RunStatus.QUEUED.value:
            return status[step] == RunStatus.COMPLETED.value
        return all(can_run(before) for before in waits[step] if before in status)

    return not any(value == RunStatus.QUEUED.value and can_run(step) for step, value in status.items())


async def _remove(session: "AsyncSession", dataset_id: str) -> None:
    """Delete the sample dataset, and everything found in it; its runs keep their timings."""
    await PostgresEnrichmentRepository(session=session).delete_by_dataset_files(dataset_id=dataset_id)
    await PostgresChunkRetrievalRepository(session=session).detach_dataset(dataset_id=dataset_id)
    files = select(FileTable.id).where(FileTable.dataset_id == dataset_id)
    await session.execute(delete(ContactTable).where(ContactTable.file_id.in_(files)))  # else outlive their file
    await PostgresDatasetRepository(session=session).delete_dataset(dataset_id=dataset_id)
    await session.commit()
    created = to_uri(f"{settings.output_uri.rstrip('/')}/{dataset_id}")
    if is_local(created):
        shutil.rmtree(Path(str(created)).expanduser(), ignore_errors=True)


async def _stop_plans(session: "AsyncSession", *, dataset_id: str) -> None:
    """Cancel the dataset's plans and wait until no worker is on them."""
    runs = PostgresEnrichmentRunRepository(session=session)
    for plan_id in {row.plan_id for row in await runs.list_plan_rows(dataset_ids=[dataset_id]) if row.plan_id}:
        await runs.cancel(plan_id=plan_id)
        await session.commit()
    while True:
        await runs.close_interrupted_runs()
        await session.commit()
        rows = await runs.list_plan_rows(dataset_ids=[dataset_id])
        if not any(row.status in {live.value for live in LIVE} for row in rows):
            return
        await session.rollback()
        session.expire_all()
        await asyncio.sleep(POLL_SECONDS)


async def clear_checks(session: "AsyncSession") -> None:
    """Stop and delete whatever an interrupted check left behind."""
    for leftover in await PostgresEnrichmentRunRepository(session=session).dataset_ids_noted(COMPUTER_CHECK_NOTE):
        await _stop_plans(session, dataset_id=leftover)
        await _remove(session, leftover)


async def check_computer(
    session: "AsyncSession",
    *,
    folder: Path,
    with_llm: bool,
    on_step: Callable[["EnrichmentRunTable"], None] = lambda row: None,
) -> None:
    """Run the timed steps over the sample files and wait for the workers to finish them.

    What an earlier check left behind (the computer was switched off during it) is cleared first.

    Args:
        session: Database session.
        folder: The sample files; filled with the standard set when empty or missing.
        with_llm: Also time the steps that call the LLM.
        on_step: Called once with each step's row when it ends.
    """
    if not folder.is_dir() or not any(folder.iterdir()):
        await asyncio.to_thread(write_sample_files, folder)
    runs = PostgresEnrichmentRunRepository(session=session)
    await clear_checks(session)
    dataset = await create_dataset(session, name=COMPUTER_CHECK_NOTE, description="Sample files; deleted when done")
    try:
        steps = [
            PlanStep(step_type=STAGING_RUN, parameters={"uri": str(folder)}),
            *(PlanStep(step_type=step) for step in steps_to_time(with_llm=with_llm)),
        ]
        plan_id = await runs.create_plan(
            dataset_id=dataset.id,
            steps=plan_step_rows(steps),
            note=COMPUTER_CHECK_NOTE,
            queued_by=None,
            approved_on=code_version(),
        )
        await session.commit()
        reported: set[str] = set()
        while True:
            session.expire_all()
            rows = await runs.plan_rows(plan_id)
            for row in rows:
                if row.date_completed and row.id not in reported:
                    reported.add(row.id)
                    on_step(row)
            if is_plan_over(rows):
                return
            await session.rollback()
            await asyncio.sleep(POLL_SECONDS)
    finally:
        await _stop_plans(session, dataset_id=dataset.id)
        await _remove(session, dataset.id)
