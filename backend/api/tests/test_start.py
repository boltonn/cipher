"""Browsing data drives never leaves the folder they are mounted in."""

from pathlib import Path

import pytest
from fastapi import HTTPException

from cipher.api.services import start


@pytest.fixture
def drives(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "drives"
    (root / "Sample drive" / "mail").mkdir(parents=True)
    (root / "Sample drive" / ".Trash").mkdir()
    (root / "Sample drive" / "notes.txt").write_text("hello")
    (tmp_path / "private").mkdir()
    (root / "Sample drive" / "way-out").symlink_to(tmp_path / "private")
    monkeypatch.setattr(start.settings, "drives_dir", root)
    return root


def test_lists_folders_and_files(drives: Path) -> None:
    listing = start.list_drive_folder(str(drives / "Sample drive"))
    assert [folder.name for folder in listing.folders] == ["mail"]
    assert [(file.name, file.filetype_group, file.size_bytes) for file in listing.files] == [("notes.txt", "text", 5)]
    assert listing.parent == str(drives)
    assert listing.folders[0].total_bytes is None


def test_drives_show_their_space(drives: Path) -> None:
    listing = start.list_drive_folder(None)
    assert listing.parent is None
    assert listing.folders[0].total_bytes and listing.folders[0].free_bytes is not None


def test_long_folders_are_described_in_part_but_counted_whole(drives: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for number in range(5):
        (drives / "Sample drive" / "mail" / f"{number}.eml").write_text("x")
    monkeypatch.setattr(start, "LISTED_FILES", 2)
    listing = start.list_drive_folder(str(drives / "Sample drive" / "mail"))
    assert ([file.name for file in listing.files], listing.file_count) == (["0.eml", "1.eml"], 5)


def test_summary_counts_everything_below(drives: Path) -> None:
    (drives / "Sample drive" / "mail" / "inbox").mkdir()
    for number in range(3):
        (drives / "Sample drive" / "mail" / "inbox" / f"{number}.eml").write_text("1234")
    summary = start.summarize_drive_folder(str(drives / "Sample drive"))
    assert (summary.file_count, summary.size_bytes, summary.is_complete) == (4, 17, True)
    assert [(item.filetype, item.count) for item in summary.by_filetype_group] == [("email", 3), ("text", 1)]
    assert not start.summarize_drive_folder(str(drives / "Sample drive"), seconds=-1).is_complete


def test_summary_of_an_unplugged_drive_is_not_found(drives: Path) -> None:
    with pytest.raises(HTTPException) as missing:
        start.summarize_drive_folder(str(drives / "unplugged"))
    assert missing.value.status_code == 404


@pytest.mark.parametrize("path", ["/etc", "{root}/../private", "{root}/Sample drive/way-out", "{root}-other"])
def test_refuses_folders_outside_the_drives(drives: Path, path: str) -> None:
    with pytest.raises(HTTPException) as refused:
        start.list_drive_folder(path.format(root=drives))
    assert refused.value.status_code == 403


def test_missing_folder_is_not_found(drives: Path) -> None:
    with pytest.raises(HTTPException) as missing:
        start.list_drive_folder(str(drives / "unplugged"))
    assert missing.value.status_code == 404


def test_off_without_a_drives_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(start.settings, "drives_dir", None)
    with pytest.raises(HTTPException) as off:
        start.list_drive_folder("/")
    assert off.value.status_code == 404
