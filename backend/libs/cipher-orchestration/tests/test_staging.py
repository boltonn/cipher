"""Staging goes on without the files it can't read, but not without the drive they are on."""

import errno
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

    def get_file_info(self, path: Path) -> dict[str, Any]:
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


async def _stage(folder: Path) -> tuple[int, list[dict]]:
    seen: list[dict] = []

    async def note(progress: dict) -> None:
        seen.append(progress)

    staged = await ingest.load_files(
        _Session(),  # ty: ignore[invalid-argument-type]
        str(folder),
        dataset_id="d",
        file_typer=_Typer(),  # ty: ignore[invalid-argument-type]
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


@pytest.mark.asyncio
async def test_staging_stops_once_the_drive_is_gone(folder: Path, monkeypatch):
    """Otherwise every file left would count as unreadable, and staging would look done."""
    monkeypatch.setattr(ingest, "is_drive_connected", lambda _: False)
    with pytest.raises(FileNotFoundError, match="still connected"):
        await _stage(folder)
