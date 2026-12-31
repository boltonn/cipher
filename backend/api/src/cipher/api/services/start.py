"""The guided start's work: browsing plugged-in drives and checking the computer in the background."""

import asyncio
import os
import shutil
import time
from collections import Counter
from contextlib import suppress
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

from fastapi import HTTPException, status
from filetyper.models.magic import MagicNumberFilterTyper
from loguru import logger

from cipher.api.settings import settings
from cipher.datastores.postgres.repositories.enrichment_run import PostgresEnrichmentRunRepository
from cipher.orchestration.computer_check import check_computer, clear_checks, is_plan_over, steps_to_time
from cipher.orchestration.session import get_session_context
from cipher.orchestration.settings import settings as pipeline_settings
from cipher.schemas.ingestion.dataset import FiletypeBreakdownItem
from cipher.schemas.ingestion.enrichment import is_read_last
from cipher.schemas.ingestion.run_plan import STAGING_RUN, RunStatus
from cipher.schemas.ingestion.start import (
    COMPUTER_CHECK_NOTE,
    CheckedStep,
    ComputerCheck,
    DriveFile,
    DriveFolder,
    DriveListing,
    DriveSummary,
    StartStatus,
)
from cipher.schemas.interaction.llm import LLMProvider
from cipher.utils.computer import computer_name, has_gpu, is_on_battery

LISTED_FILES = 500
"""Files a listing describes; sizes and dates are read one by one, which is slow on a spinning drive."""
SUMMARY_SECONDS = 4.0
"""How long counting a folder may take before it answers with what it has."""
SYSTEM_FOLDERS = frozenset({"System Volume Information", "lost+found"})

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


@cache
def _filetyper() -> MagicNumberFilterTyper:
    return MagicNumberFilterTyper()


def _type_by_name(name: str) -> tuple[str, str]:
    """A file's type and type group, from its extension alone."""
    found = _filetyper().match_extension(Path(name).suffix)
    return (found["filetype"], found["filetype_group"]) if found else ("unknown", "unknown")


def _date_modified(entry: os.DirEntry[str]) -> datetime | None:
    try:
        return datetime.fromtimestamp(entry.stat().st_mtime, tz=UTC)
    except (OSError, OverflowError, ValueError):
        return None


def _describe_folder(entry: os.DirEntry[str], *, is_drive: bool) -> DriveFolder:
    described = DriveFolder(name=entry.name, path=entry.path, date_modified=_date_modified(entry))
    if is_drive:
        with suppress(OSError):
            space = shutil.disk_usage(entry.path)
            described.total_bytes, described.free_bytes = space.total, space.free
    return described


def _describe_file(entry: os.DirEntry[str]) -> DriveFile:
    filetype, filetype_group = _type_by_name(entry.name)
    try:
        size = entry.stat().st_size
    except OSError:
        size = 0
    return DriveFile(
        name=entry.name,
        filetype=filetype,
        filetype_group=filetype_group,
        size_bytes=size,
        date_modified=_date_modified(entry),
    )


def list_drive_folder(path: str | None) -> DriveListing:
    """One folder at or below `drives_root()`; links out of it and system folders aren't listed."""
    root = drives_root()
    folder = drive_folder(path)
    folders: list[os.DirEntry[str]] = []
    files: list[os.DirEntry[str]] = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.name.startswith((".", "$")) or entry.name in SYSTEM_FOLDERS:
                    continue
                if not entry.is_dir():
                    files.append(entry)
                elif Path(entry.path).resolve().is_relative_to(root):
                    folders.append(entry)
    except OSError as exc:
        raise _unreadable(folder, exc) from exc
    for found in (folders, files):
        found.sort(key=lambda entry: entry.name.casefold())
    return DriveListing(
        path=str(folder),
        name=folder.name,
        parent=None if folder == root else str(folder.parent),
        folders=[_describe_folder(entry, is_drive=folder == root) for entry in folders],
        files=[_describe_file(entry) for entry in files[:LISTED_FILES]],
        file_count=len(files),
    )


def _unreadable(folder: Path, exc: OSError) -> HTTPException:
    logger.warning(f"Can't read {folder}: {exc}")
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail="Can't open that folder. Is the drive still plugged in?"
    )


def summarize_drive_folder(path: str, *, seconds: float = SUMMARY_SECONDS) -> DriveSummary:
    """Count the files in a folder and below it, as staging will find them, stopping after `seconds`."""
    folder = drive_folder(path)
    deadline = time.monotonic() + seconds
    groups: Counter[str] = Counter()
    size = 0
    last_count = last_bytes = 0
    is_complete = True

    def refuse(exc: OSError) -> None:
        if exc.filename == str(folder):
            raise _unreadable(folder, exc) from exc

    for directory, _, names in os.walk(folder, onerror=refuse):
        for name in names:
            with suppress(OSError):
                file_size = os.stat(os.path.join(directory, name)).st_size
                group = _type_by_name(name)[1]
                size += file_size
                groups[group] += 1
                if is_read_last(filetype_group=group, size=file_size):
                    last_count += 1
                    last_bytes += file_size
            if time.monotonic() > deadline:
                is_complete = False
                break
        if not is_complete:
            break
    if last_count == groups.total():
        last_count = last_bytes = 0
    return DriveSummary(
        read_last_count=last_count,
        read_last_bytes=last_bytes,
        file_count=groups.total(),
        size_bytes=size,
        by_filetype_group=[FiletypeBreakdownItem(filetype=group, count=count) for group, count in groups.most_common()],
        is_complete=is_complete,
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
    if rows:
        steps = [
            CheckedStep(
                step_type=row.enrichment_type,
                status=RunStatus(row.status),
                unit=row.unit,
                unit_count=row.unit_count,
                duration_seconds=row.duration_seconds,
                error_message=row.error_message,
            )
            for row in rows
        ]
    else:
        steps = [
            CheckedStep(step_type=step, status=RunStatus.QUEUED)
            for step in (STAGING_RUN, *steps_to_time(with_llm=_has_local_llm()))
        ]
    return StartStatus(
        is_available=settings.drives_dir is not None,
        computer=computer,
        has_gpu=await asyncio.to_thread(has_gpu),
        is_on_battery=is_on_battery(),
        is_checking=is_checking,
        has_results=await runs.has_results(except_note=COMPUTER_CHECK_NOTE),
        is_timed=not is_checking and await runs.is_timed(computer=computer, note=COMPUTER_CHECK_NOTE),
        check=ComputerCheck(date_created=min((row.date_created for row in rows), default=None), steps=steps),
    )


def _has_local_llm() -> bool:
    return settings.llm.provider == LLMProvider.LOCAL


async def _run_check() -> None:
    try:
        async with get_session_context() as session:
            await check_computer(
                session,
                folder=pipeline_settings.sample_files_dir.expanduser(),
                with_llm=_has_local_llm(),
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
