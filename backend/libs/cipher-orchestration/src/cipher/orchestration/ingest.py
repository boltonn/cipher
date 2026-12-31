"""File ingestion workflow - orchestrates loading and analysis."""

import asyncio
import hashlib
import threading
import time
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager, suppress
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

import anyio
import anyio.to_thread
from loguru import logger
from sqlalchemy import select
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresDatasetRepository,
    PostgresFileRepository,
)
from cipher.datastores.postgres.tables.file import FileTable
from cipher.schemas.ingestion.dataset import Dataset, DatasetCreate, FiletypeBreakdownItem
from cipher.schemas.ingestion.enrichment import READ_LAST_BYTES, is_read_last
from cipher.schemas.ingestion.file import FileCreate
from cipher.schemas.ingestion.run_plan import LargeFiles
from cipher.utils.uri import (
    MAX_IN_MEMORY_BYTES,
    FoundFile,
    is_drive_connected,
    is_local,
    is_on_hard_disk,
    list_files,
    local_copy,
    local_path,
    read_bytes,
)

if TYPE_CHECKING:
    from filetyper.models.main import FileTyper
    from filetyper.schemas import FileTypeInfo
    from sqlalchemy.ext.asyncio import AsyncSession

MAX_UNREADABLE_PATHS = 20
"""How many of the files staging had to leave out it names; the rest are only counted."""


PROGRESS_SECONDS = 1
"""How often staging says how far it is, also in the middle of a batch: a few big files can take many minutes."""


BATCH_BYTES = 10_000_000_000
"""A batch is also written once it holds this much, so stopping among big files loses little."""


# Local files smaller than this are typed one at a time (see `load_files`).
SMALL_LOCAL_BYTES = 256_000


async def create_dataset(
    session: "AsyncSession",
    name: str,
    description: str | None = None,
) -> Dataset:
    """Create a new dataset and return it."""
    dataset_repo = PostgresDatasetRepository(session=session)
    dataset_create = DatasetCreate(name=name, description=description)
    dataset = await dataset_repo.add_dataset(dataset=dataset_create)
    await session.commit()
    logger.success(f"Created dataset: {dataset.name} (ID: {dataset.id})")
    return dataset


async def get_dataset(
    session: "AsyncSession",
    dataset_id: str,
) -> Dataset | None:
    """Retrieve an existing dataset by ID."""
    dataset_repo = PostgresDatasetRepository(session=session)
    return await dataset_repo.get_dataset_by_id(dataset_id=dataset_id)


@asynccontextmanager
async def _reporting(report: Callable[[], Awaitable[None]]) -> AsyncIterator[None]:
    """Call `report` every `PROGRESS_SECONDS` until the block ends."""

    async def repeat() -> None:
        while True:
            await asyncio.sleep(PROGRESS_SECONDS)
            await report()

    reporting = asyncio.create_task(repeat())
    try:
        yield
    finally:
        reporting.cancel()
        with suppress(asyncio.CancelledError):
            await reporting


def _location(uri: str) -> str:
    """The `file.path` of a file staged from here."""
    return local_path(uri).resolve().as_posix() if is_local(uri) else "/" + uri.removeprefix("s3://")


def _count_large(large: "list[tuple[FoundFile, FileTypeInfo]]", *, is_left: bool) -> LargeFiles:
    counts = Counter((info["filetype"], info["filetype_group"]) for _, info in large)
    return LargeFiles(
        count=len(large),
        bytes=sum(found.size for found, _ in large),
        by_filetype=[
            FiletypeBreakdownItem(filetype=filetype, filetype_group=group, count=count)
            for (filetype, group), count in counts.most_common()
        ],
        is_left=is_left,
    )


def _file_create(
    file_typer: "FileTyper", found: FoundFile, *, dataset_id: str, on_read: Callable[[int], None] | None = None
) -> FileCreate:
    """Type and hash one found file: by path when local, from bytes (or a temp copy if huge) when remote."""
    name = PurePosixPath(found.relative_path).name
    info: dict[str, Any]
    if is_local(found.uri):
        path = local_path(found.uri)
        info = file_typer.get_file_info(path, on_read=on_read)
        location, uri = path.resolve().as_posix(), path.as_uri()
    elif found.size <= MAX_IN_MEMORY_BYTES:
        data = read_bytes(found.uri)
        md5, sha256 = hashlib.md5(data).hexdigest(), hashlib.sha256(data).hexdigest()
        described = file_typer.describe(md5=md5, sha256=sha256, size=len(data), data=data, name=name)
        info = {**described, "md5": md5, "sha256": sha256, "size": len(data)}
        location, uri = "/" + found.uri.removeprefix("s3://"), found.uri
    else:
        with local_copy(found.uri) as copy:
            info = file_typer.get_file_info(copy, name=name)
        location, uri = "/" + found.uri.removeprefix("s3://"), found.uri
    return FileCreate(
        dataset_id=dataset_id,
        filename=name,
        path=location,
        uri=uri,
        device=None if is_local(uri) else uri.removeprefix("s3://").split("/", 1)[0],
        filetype_group=info["filetype_group"],
        filetype=info["filetype"],
        filetype_name=info.get("filetype_name"),
        md5=info["md5"],
        sha256=info["sha256"],
        mime_type=info["mime_type"],
        size=info["size"],
        date_created=found.date_modified,
        date_last_updated=found.date_modified,
        compression=info.get("compression"),
        is_encrypted=info["is_encrypted"],
        page_count=info["page_count"],
    )


async def load_files(
    session: "AsyncSession",
    uri: str,
    *,
    dataset_id: str,
    file_typer: "FileTyper",
    include: Sequence[str] = (),
    exclude: Sequence[str] = (),
    limit: int | None = None,
    leave_large: bool = False,
    batch_size: int = 100,
    concurrency: int | None = None,
    on_progress: Callable[[dict], Awaitable[None]] | None = None,
) -> int:
    """Crawl a directory or `s3://bucket/prefix/` into `file` rows (typed and hashed, nothing copied).

    Files already staged (same `path`) are skipped, so an interrupted crawl resumes. What can't be read in a local
    folder (no permission, a bad sector) is left out and tried again by the next crawl.

    Args:
        session: Database session.
        uri: Where the files are (read-only).
        dataset_id: Dataset to stage into.
        file_typer: The filetyper.
        include: Globs a file's path below `uri` must match (any).
        exclude: Globs that drop a file.
        limit: Stop after this many new files.
        leave_large: Leave a local folder's large files that no analytic reads (`is_read_last`) for another run
            without this, unless there are no others to stage. They are typed, not hashed, and get no row.
        batch_size: Most files typed (concurrently) and written per round trip (at most about `BATCH_BYTES`).
        concurrency: Files typed at once. Default: 16 for remote files (their reads overlap); for local ones,
            one at a time under `SMALL_LOCAL_BYTES` (their typing holds the GIL, so threads were slower) and
            four at a time above it (hashing big files releases it), or one at a time on a spinning disk.
        on_progress: Awaited with `{found, identified, staged, already_staged, unreadable, unreadable_paths, total,
            bytes_read, total_bytes, seconds, is_listing_done, large}` once a local folder's files are counted (`total` and
            `total_bytes`, None for a bucket), every `PROGRESS_SECONDS` and at the end. `identified` are the files
            typed, of which `staged` are written; `total_bytes` leaves out what was already staged. `large` is a
            `LargeFiles`, of the files `leave_large` is about; `total` leaves out the ones it left.

    Returns:
        The number of files staged by this run.

    Raises:
        FileNotFoundError: The folder can't be read any more, as when its drive is unplugged.
    """
    file_repo = PostgresFileRepository(session=session)
    staged_paths = set((await session.scalars(select(FileTable.path).where(FileTable.dataset_id == dataset_id))).all())
    if concurrency or not is_local(uri):
        small_limiter = large_limiter = anyio.CapacityLimiter(concurrency or 16)
    else:
        small_limiter = anyio.CapacityLimiter(1)
        # a USB hard disk read 110 MB/s one file at a time, 68 MB/s with four at once
        large_limiter = small_limiter if is_on_hard_disk(uri) else anyio.CapacityLimiter(4)
    total = total_bytes = None  # a bucket is listed page by page: counting it first would list it twice
    large: list[tuple[FoundFile, FileTypeInfo]] = []
    left: list[FoundFile] = []
    if is_local(uri):
        size = 0
        with tqdm(desc="Finding files", unit=" file") as finding:
            async for found in list_files(uri, include=include, exclude=exclude, on_error=lambda _: finding.update(1)):
                finding.update(1)
                size += found.size
                if leave_large and found.size >= READ_LAST_BYTES:
                    with suppress(OSError):  # what can't be read is reported when its turn comes
                        info = await anyio.to_thread.run_sync(file_typer.infer_path, local_path(found.uri))
                        if is_read_last(filetype_group=info["filetype_group"], size=found.size):
                            large.append((found, info))
        is_only_large = len(large) == finding.n
        large = [(found, info) for found, info in large if _location(found.uri) not in staged_paths]
        left = [] if is_only_large else [found for found, _ in large]
        size -= sum(found.size for found in left)
        total = finding.n - len(left)
        total = total if limit is None else min(total, limit)
        total_bytes = size if limit is None else None
    progress: dict[str, Any] = {
        "found": 0,
        "identified": 0,
        "staged": 0,
        "already_staged": 0,
        "unreadable": 0,
        "unreadable_paths": [],
        "total": total,
        "bytes_read": 0,
        "total_bytes": total_bytes,
        "seconds": 0.0,
        "is_listing_done": False,
        "large": _count_large(large, is_left=bool(left)).model_dump() if large else None,
    }
    left_uris = {found.uri for found in left}
    if on_progress and total is not None:
        await on_progress(dict(progress))
    began = time.monotonic()
    counting = threading.Lock()  # files are read in threads
    is_stopping = threading.Event()  # which would otherwise read a big file to its end

    async def report() -> None:
        if on_progress:
            progress["seconds"] = round(time.monotonic() - began, 1)
            await on_progress(dict(progress))

    pbar = tqdm(total=total, desc="Loading files", unit=" file")

    def check_connected(reason: OSError | None = None) -> None:
        if is_local(uri) and not local_path(uri).is_file() and not is_drive_connected(uri):
            raise FileNotFoundError(
                f"{local_path(uri)} can't be read any more. Is its drive still connected?"
            ) from reason

    def leave_out(error: OSError, path: str) -> None:
        check_connected(error)
        progress["unreadable"] += 1
        if len(progress["unreadable_paths"]) < MAX_UNREADABLE_PATHS:
            progress["unreadable_paths"].append(path)
        pbar.update(1)
        logger.warning(f"Left out {path}: {error.strerror or error}")

    async def type_one(found: FoundFile) -> FileCreate | None:
        unread = found.size

        def count(size: int) -> None:
            nonlocal unread
            if is_stopping.is_set():
                raise InterruptedError
            unread -= size
            with counting:
                progress["bytes_read"] += size

        try:
            create = await anyio.to_thread.run_sync(
                lambda: _file_create(file_typer, found, dataset_id=dataset_id, on_read=count),
                limiter=small_limiter if found.size < SMALL_LOCAL_BYTES else large_limiter,
            )
            progress["identified"] += 1
            count(unread)
            return create
        except asyncio.CancelledError:
            is_stopping.set()
            raise
        except OSError as exc:
            if not is_local(found.uri):
                raise
            leave_out(exc, found.relative_path)
            count(unread)
            return None

    writing: asyncio.Task[None] | None = None

    async def write(creates: list[FileCreate]) -> None:
        await file_repo.bulk_upsert_files(creates)
        await session.commit()
        progress["staged"] += len(creates)
        pbar.update(len(creates))

    async def flush(batch: list[FoundFile]) -> None:
        """Type a batch, then write it while the next batch is typed (one write in flight)."""
        nonlocal writing
        creates = [create for create in await asyncio.gather(*(type_one(found) for found in batch)) if create]
        if writing is not None:
            await writing
        writing = asyncio.create_task(write(creates))

    async with _reporting(report):
        batch: list[FoundFile] = []
        async for found in list_files(
            uri,
            include=include,
            exclude=exclude,
            on_error=lambda exc: leave_out(exc, Path(exc.filename).relative_to(local_path(uri)).as_posix()),
        ):
            if found.uri in left_uris:
                continue
            progress["found"] += 1
            if _location(found.uri) in staged_paths:
                progress["already_staged"] += 1
                if total_bytes is not None:
                    total_bytes -= found.size
                    progress["total_bytes"] = total_bytes
                if limit is None:
                    pbar.update(1)
                continue
            batch.append(found)
            if limit is not None and progress["staged"] + len(batch) >= limit:
                break
            if len(batch) >= batch_size or sum(it.size for it in batch) >= BATCH_BYTES:
                await flush(batch)
                batch = []
        if total:
            check_connected()
        progress["is_listing_done"] = True
        if batch:
            await flush(batch)
        if writing is not None:
            await writing
    await report()
    pbar.close()

    if progress["staged"]:
        await PostgresDatasetRepository(session=session).mark_staged(dataset_id=dataset_id)
        await session.commit()
    logger.success(
        f"Staged {progress['staged']} files into dataset {dataset_id} "
        f"({progress['already_staged']} already staged, {progress['found']} found, {progress['unreadable']} unreadable)"
    )
    return progress["staged"]
