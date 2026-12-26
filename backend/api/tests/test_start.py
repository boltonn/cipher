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


def test_lists_folders_and_counts_files(drives: Path) -> None:
    listing = start.list_drive_folder(str(drives / "Sample drive"))
    assert [folder.name for folder in listing.folders] == ["mail"]
    assert listing.parent == str(drives)
    assert start.list_drive_folder(None).parent is None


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
