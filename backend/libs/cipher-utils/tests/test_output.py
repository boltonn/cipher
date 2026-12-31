import asyncio
import hashlib
from io import BytesIO
from pathlib import Path

import pytest

from cipher.utils.output import OutputStore
from cipher.utils.uri import (
    is_drive_connected,
    is_on_hard_disk,
    list_files,
    local_copy,
    local_path,
    matches,
    read_bytes,
)


def test_local_path_decodes_file_uris(tmp_path: Path) -> None:
    file = tmp_path / "a b%.txt"
    file.write_bytes(b"hi")
    assert local_path(file.as_uri()) == file
    assert local_path(str(file)) == file
    assert read_bytes(file.as_uri()) == b"hi"
    with local_copy(file.as_uri()) as same:
        assert same == file
    with pytest.raises(ValueError):
        local_path("s3://bucket/key")


def test_stream_write_hashes_and_dedups(tmp_path: Path) -> None:
    store = OutputStore(tmp_path / "out")
    content = b"x" * 3_000_000
    first = store.put_stream(BytesIO(content))
    second = store.put_stream(BytesIO(content))

    assert first.sha256 == hashlib.sha256(content).hexdigest()
    assert first.md5 == hashlib.md5(content).hexdigest()
    assert first.size == len(content)
    assert (first.is_new, second.is_new) == (True, False)
    assert read_bytes(first.uri) == content
    assert list(store.scratch_dir.iterdir()) == []


def test_writer_discards_on_error(tmp_path: Path) -> None:
    store = OutputStore(tmp_path / "out")
    with pytest.raises(RuntimeError), store.writer() as writer:
        writer.write(b"partial")
        raise RuntimeError("limit tripped")
    assert list(store.scratch_dir.iterdir()) == []
    assert not store.exists(hashlib.sha256(b"partial").hexdigest())


def test_put_file_move_and_copy(tmp_path: Path) -> None:
    store = OutputStore(tmp_path / "out")
    scratch = tmp_path / "member.bin"
    scratch.write_bytes(b"member")
    copied = store.put_file(scratch)
    assert scratch.exists() and copied.is_new
    moved = store.put_file(scratch, move=True)
    assert not scratch.exists() and not moved.is_new
    assert read_bytes(moved.uri) == b"member"
    assert list(store.scratch_dir.iterdir()) == []


def test_list_files_filters(tmp_path: Path) -> None:
    (tmp_path / "mail").mkdir()
    (tmp_path / "mail" / "a.eml").write_bytes(b"a")
    (tmp_path / "b.pdf").write_bytes(b"bb")
    (tmp_path / "skip.tmp").write_bytes(b"")

    async def found(**globs):
        return sorted([f.relative_path async for f in list_files(tmp_path, **globs)])

    assert asyncio.run(found()) == ["b.pdf", "mail/a.eml", "skip.tmp"]
    assert asyncio.run(found(exclude=["*.tmp"])) == ["b.pdf", "mail/a.eml"]
    assert asyncio.run(found(include=["mail/*"])) == ["mail/a.eml"]
    assert matches("x/y/z.pdf", include=["*.pdf"]) and not matches("a.pdf", exclude=["*.pdf"])


def test_list_files_reports_what_it_cannot_read(tmp_path: Path, monkeypatch) -> None:
    for name in ("a.txt", "bad.txt"):
        (tmp_path / name).write_bytes(b"x")
    is_file = Path.is_file

    def fail_on_bad(path: Path) -> bool:
        if path.name == "bad.txt":
            raise PermissionError(13, "Permission denied", str(path))
        return is_file(path)

    monkeypatch.setattr(Path, "is_file", fail_on_bad)
    left_out: list[str] = []

    async def found(**options):
        return [f.relative_path async for f in list_files(tmp_path, **options)]

    assert asyncio.run(found(on_error=lambda exc: left_out.append(Path(exc.filename).name))) == ["a.txt"]
    assert left_out == ["bad.txt"]
    with pytest.raises(PermissionError):
        asyncio.run(found())


def test_an_empty_or_missing_folder_is_no_connected_drive(tmp_path: Path) -> None:
    assert not is_drive_connected(tmp_path / "gone")
    assert not is_drive_connected(tmp_path)
    (tmp_path / "a.txt").write_bytes(b"x")
    assert is_drive_connected(tmp_path)


@pytest.mark.parametrize(("rotational", "expected"), [("1\n", True), ("0\n", False), (None, False)])
def test_is_on_hard_disk_asks_the_disk_of_a_partition(tmp_path: Path, monkeypatch, rotational, expected):
    partition = tmp_path / "sys/sda/sda1"
    partition.mkdir(parents=True)
    (partition / "partition").write_text("1")
    if rotational:
        (partition.parent / "queue").mkdir()
        (partition.parent / "queue/rotational").write_text(rotational)
    resolve = Path.resolve
    monkeypatch.setattr(
        Path, "resolve", lambda self, *a, **k: partition if "/dev/block/" in str(self) else resolve(self, *a, **k)
    )
    assert is_on_hard_disk(tmp_path) is expected
