"""The list of file types, and the offline map a browser reads in ranges."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from cipher.api import main
from cipher.api.services.filetype_selection import registry_filetypes, registry_groups


def test_every_filetype_is_listed_once_with_its_group() -> None:
    names = [it.filetype for it in registry_filetypes()]
    assert len(names) == len(set(names)) == len(registry_groups())
    assert next(it for it in registry_filetypes() if it.filetype == "pdf").filetype_group == "document"


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.get("/map")(main.world_map)
    return TestClient(app)


def test_the_map_is_read_in_ranges(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "world.pmtiles").write_bytes(b"0123456789")
    monkeypatch.setattr(main.settings, "map_file", tmp_path / "world.pmtiles")
    part = client.get("/map", headers={"Range": "bytes=2-5"})
    assert (part.status_code, part.content, part.headers["content-range"]) == (206, b"2345", "bytes 2-5/10")
    assert part.headers["cache-control"] == "no-store"


def test_no_map_is_a_404(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main.settings, "map_file", None)
    assert client.get("/map").status_code == 404
