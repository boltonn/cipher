"""Staging goes on without the files it can't read, but not without the drive they are on."""

import errno
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from cipher.orchestration import ingest


class _Session:
    """Stands in for the database: nothing staged yet, and nothing kept."""

    async def scalars(self, _) -> SimpleNamespace:
        return SimpleNamespace(all=list)

    async def commit(self) -> None: ...


class _Files:
    def __init__(self, session) -> None: ...

    async def bulk_upsert_files(self, files: list) -> None: ...


class _Datasets:
    def __init__(self, session) -> None: ...

    async def mark_staged(self, *, dataset_id: str) -> None: ...


class _Typer:
    """Can't read any file named `unreadable`, like one in a bad sector."""

    def infer_path(self, path: Path) -> dict[str, Any]:
        is_video = path.suffix == ".mp4"
        return {"filetype": "mp4" if is_video else "pdf", "filetype_group": "video" if is_video else "document"}

    def get_file_info(self, path: Path, *, on_read=None) -> dict[str, Any]:
        if on_read:
            on_read(1)
        if path.stem == "unreadable":
            raise OSError(errno.EIO, "Input/output error", str(path))
        return {
            "filetype_group": "text",
            "filetype": "txt",
            "md5": "m",
            "sha256": "s",
            "mime_type": "text/plain",
            "size": 1,
            "is_encrypted": False,
            "page_count": None,
        }


@pytest.fixture
def folder(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setattr(ingest, "PostgresFileRepository", _Files)
    monkeypatch.setattr(ingest, "PostgresDatasetRepository", _Datasets)
    for path in ("a.txt", "deeper/unreadable.txt", "deeper/z.txt"):
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_text("x")
    return tmp_path


async def _stage(folder: Path, *, leave_large: bool = False) -> tuple[int, list[dict]]:
    seen: list[dict] = []

    async def note(progress: dict) -> None:
        seen.append(progress)

    staged = await ingest.load_files(
        _Session(),  # ty: ignore[invalid-argument-type]
        str(folder),
        dataset_id="d",
        file_typer=_Typer(),  # ty: ignore[invalid-argument-type]
        leave_large=leave_large,
        on_progress=note,
    )
    return staged, seen


@pytest.mark.asyncio
async def test_a_file_that_cannot_be_read_is_left_out_and_named(folder: Path):
    staged, seen = await _stage(folder)
    assert staged == 2
    assert (seen[0]["total"], seen[0]["staged"]) == (3, 0)
    assert (seen[-1]["unreadable"], seen[-1]["unreadable_paths"]) == (1, ["deeper/unreadable.txt"])
    assert seen[-1]["staged"] + seen[-1]["unreadable"] == seen[-1]["total"]
    assert seen[-1]["is_listing_done"]
    assert seen[-1]["identified"] == 2
    assert seen[0]["total_bytes"] == seen[-1]["bytes_read"] == 3


@pytest.mark.asyncio
async def test_progress_is_reported_in_the_middle_of_a_file(folder: Path, monkeypatch):
    """A few big files are one batch, and that would show nothing until the last one is read."""
    monkeypatch.setattr(ingest, "PROGRESS_SECONDS", 0.01)
    reported = threading.Event()
    seen: list[dict] = []

    class _Slow(_Typer):
        def get_file_info(self, path: Path, *, on_read=None) -> dict[str, Any]:
            info = super().get_file_info(path, on_read=on_read)
            assert reported.wait(5)
            return info

    async def note(progress: dict) -> None:
        seen.append(progress)
        if progress["bytes_read"] and not progress["identified"]:
            reported.set()

    await ingest.load_files(
        _Session(),  # ty: ignore[invalid-argument-type]
        str(folder / "a.txt"),
        dataset_id="d",
        file_typer=_Slow(),  # ty: ignore[invalid-argument-type]
        on_progress=note,
    )
    assert reported.is_set()
    assert seen[-1]["identified"] == seen[-1]["staged"] == 1


@pytest.mark.asyncio
async def test_staging_stops_once_the_drive_is_gone(folder: Path, monkeypatch):
    """Otherwise every file left would count as unreadable, and staging would look done."""
    monkeypatch.setattr(ingest, "is_drive_connected", lambda _: False)
    with pytest.raises(FileNotFoundError, match="still connected"):
        await _stage(folder)


@pytest.mark.asyncio
async def test_large_videos_are_typed_and_left_for_last(folder: Path, monkeypatch):
    """No analytic reads them, and hashing them would hold up the ones that can start."""
    monkeypatch.setattr("cipher.schemas.ingestion.enrichment.READ_LAST_BYTES", 5)
    monkeypatch.setattr(ingest, "READ_LAST_BYTES", 5)
    (folder / "small.mp4").write_bytes(b"x")
    (folder / "large.mp4").write_bytes(b"x" * 10)
    (folder / "large.pdf").write_bytes(b"x" * 10)

    staged, seen = await _stage(folder, leave_large=True)
    assert staged == 4  # a.txt, z.txt, small.mp4, large.pdf
    assert seen[0]["large"] == {
        "count": 1,
        "bytes": 10,
        "by_filetype": [{"filetype": "mp4", "filetype_group": "video", "count": 1}],
        "is_left": True,
    }
    assert seen[-1]["total"] == seen[-1]["staged"] + seen[-1]["unreadable"] == 5
    assert seen[-1]["total_bytes"] == seen[-1]["bytes_read"] == 14

    staged, seen = await _stage(folder)
    assert (staged, seen[-1]["large"]) == (5, None)


@pytest.mark.asyncio
async def test_a_folder_of_only_large_videos_is_staged_at_once(folder: Path, monkeypatch):
    monkeypatch.setattr("cipher.schemas.ingestion.enrichment.READ_LAST_BYTES", 5)
    monkeypatch.setattr(ingest, "READ_LAST_BYTES", 5)
    videos = folder / "videos"
    videos.mkdir()
    (videos / "large.mp4").write_bytes(b"x" * 10)
    staged, seen = await _stage(videos, leave_large=True)
    assert staged == 1
    assert (seen[0]["large"]["count"], seen[0]["large"]["is_left"]) == (1, False)
