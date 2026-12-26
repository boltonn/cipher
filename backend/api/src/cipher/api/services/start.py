"""The guided start's work: browsing plugged-in drives and checking the computer in the background."""

import asyncio
import os
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException, status
from loguru import logger

from cipher.api.settings import settings
from cipher.datastores.postgres.repositories.enrichment_run import PostgresEnrichmentRunRepository
from cipher.orchestration.computer_check import check_computer, clear_checks, is_plan_over
from cipher.orchestration.session import get_session_context
from cipher.orchestration.settings import settings as pipeline_settings
from cipher.schemas.ingestion.run_plan import RunStatus
from cipher.schemas.ingestion.start import (
    COMPUTER_CHECK_NOTE,
    CheckedStep,
    ComputerCheck,
    DriveFolder,
    DriveListing,
    StartStatus,
)
from cipher.schemas.interaction.llm import LLMProvider
from cipher.utils.computer import computer_name, has_gpu, is_on_battery

_check: asyncio.Task[None] | None = None
_date_check_began: datetime | None = None


def drives_root() -> Path:
    """The folder drives appear in; 404 where the guided start is off."""
    if settings.drives_dir is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Browsing drives is off here.")
    return settings.drives_dir.expanduser().resolve()


def drive_folder(path: str | None) -> Path:
    """The folder with links followed; 403 when that leads outside `drives_root()`."""
    root = drives_root()
    folder = Path(path).resolve() if path else root
    if not folder.is_relative_to(root):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="That folder isn't on a data drive.")
    return folder


def list_drive_folder(path: str | None) -> DriveListing:
    """One folder at or below `drives_root()`; links out of it aren't listed."""
    root = drives_root()
    folder = drive_folder(path)
    folders: list[DriveFolder] = []
    file_count = 0
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_dir():
                    if not entry.name.startswith((".", "$")) and Path(entry.path).resolve().is_relative_to(root):
                        folders.append(DriveFolder(name=entry.name, path=entry.path))
                else:
                    file_count += 1
    except OSError as exc:
        logger.warning(f"Can't list {folder}: {exc}")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Can't open that folder. Is the drive still plugged in?"
        ) from exc
    return DriveListing(
        path=str(folder),
        name=folder.name,
        parent=None if folder == root else str(folder.parent),
        folders=sorted(folders, key=lambda found: found.name.casefold()),
        file_count=file_count,
    )


def _is_checking() -> bool:
    return _check is not None and not _check.done()


async def start_status(runs: PostgresEnrichmentRunRepository) -> StartStatus:
    """What the start screen opens on."""
    computer = await asyncio.to_thread(computer_name)
    is_checking = _is_checking()
    rows = await runs.latest_plan_noted(COMPUTER_CHECK_NOTE)
    if is_checking and _date_check_began is not None:
        rows = [row for row in rows if row.date_created >= _date_check_began]
    # The workers carry on with a check that was cut off by a restart.
    is_checking = is_checking or (bool(rows) and not is_plan_over(rows))
    check = None
    if rows:
        check = ComputerCheck(
            date_created=min(row.date_created for row in rows),
            steps=[
                CheckedStep(
                    step_type=row.enrichment_type, status=RunStatus(row.status), error_message=row.error_message
                )
                for row in rows
            ],
        )
    return StartStatus(
        is_available=settings.drives_dir is not None,
        computer=computer,
        has_gpu=await asyncio.to_thread(has_gpu),
        is_on_battery=is_on_battery(),
        is_checking=is_checking,
        has_results=await runs.has_results(except_note=COMPUTER_CHECK_NOTE),
        is_timed=not is_checking and await runs.is_timed(computer=computer, note=COMPUTER_CHECK_NOTE),
        check=check,
    )


async def _run_check() -> None:
    try:
        async with get_session_context() as session:
            await check_computer(
                session,
                folder=pipeline_settings.sample_files_dir.expanduser(),
                with_llm=settings.llm.provider == LLMProvider.LOCAL,
            )
    except Exception as exc:  # noqa: BLE001 -- nothing awaits this task; the status shows how far it got
        logger.exception(exc)


async def start_check(runs: PostgresEnrichmentRunRepository) -> None:
    """Begin timing this computer; 409 while anything is being processed (it would skew the timings)."""
    global _check, _date_check_began
    drives_root()
    if is_on_battery():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Plug in the charger first.")
    if _is_checking() or await runs.is_processing():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Wait until processing is done.")
    _date_check_began = datetime.now(UTC)
    _check = asyncio.create_task(_run_check())


async def stop_check() -> None:
    """Stop the check and wait until its sample dataset is gone."""
    if _check is not None and not _check.done():
        _check.cancel()
        with suppress(asyncio.CancelledError):
            await _check
        return
    async with get_session_context() as session:
        await clear_checks(session)
