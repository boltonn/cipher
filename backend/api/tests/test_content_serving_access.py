import re
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import HTTPException

from cipher.api.deps.access import DatasetAccess, require_content_access
from cipher.api.routes.faces import _require_faces
from cipher.datastores.base.face import FaceRepository
from cipher.datastores.base.file import FileRepository
from cipher.schemas.ingestion.user import User

API_SOURCE = Path(__file__).parents[1] / "src" / "cipher" / "api"


class Files:
    """Content `ds_a` holds: one image."""

    async def sha256s_in_datasets(self, *, sha256s: list[str], dataset_ids: list[str]) -> set[str]:
        return {sha256 for sha256 in sha256s if sha256 == "sha_a" and "ds_a" in dataset_ids}


class Faces:
    """Faces the reader's scoped session can see: `face_a` in `sha_a`, `face_b` in `sha_b`; others are hidden."""

    async def get_image_ids(self, face_ids: list[str]) -> list[str]:
        return sorted({"face_a": "sha_a", "face_b": "sha_b"}[id] for id in face_ids if id in ("face_a", "face_b"))


def _access(dataset_ids: frozenset[str] | None) -> DatasetAccess:
    return DatasetAccess(user=cast(User, SimpleNamespace(id="u_1")), dataset_ids=dataset_ids)


async def _faces(face_ids: list[str], *, dataset_ids: frozenset[str] | None) -> None:
    await _require_faces(
        face_ids=face_ids,
        access=_access(dataset_ids),
        datastore=cast(FaceRepository, Faces()),
        file_datastore=cast(FileRepository, Files()),
    )


async def test_content_is_served_only_from_readable_datasets():
    """An image (by sha256) needs a copy in one of the reader's datasets; admins skip the check."""
    files = cast(FileRepository, Files())
    await require_content_access(sha256s=["sha_a"], access=_access(frozenset({"ds_a"})), file_datastore=files)
    await require_content_access(sha256s=["sha_b"], access=_access(None), file_datastore=files)
    with pytest.raises(HTTPException) as error:
        await require_content_access(sha256s=["sha_a"], access=_access(frozenset({"ds_b"})), file_datastore=files)
    assert error.value.status_code == 403


async def test_face_guard_refuses_faces_the_reader_cannot_see():
    """A face hidden from the reader is 404 at the guard, not waved through to a repository that may not be scoped."""
    readable = frozenset({"ds_a"})
    await _faces(["face_a"], dataset_ids=readable)
    await _faces(["face_hidden"], dataset_ids=None)
    for face_ids, status in ((["face_hidden"], 404), (["face_b"], 403), (["face_a", "face_b"], 403)):
        with pytest.raises(HTTPException) as error:
            await _faces(face_ids, dataset_ids=readable)
        assert error.value.status_code == status


def test_no_content_response_is_publicly_cacheable():
    """Content is served after an access check, so a shared cache (proxy, CDN) must never keep it."""
    public = re.compile(r"""["']public\b|Cache-Control["']?\s*[:=]\s*["'][^"']*\bpublic\b""")
    offenders = [
        f"{path.relative_to(API_SOURCE)}:{number}"
        for path in API_SOURCE.rglob("*.py")
        for number, line in enumerate(path.read_text().splitlines(), start=1)
        if public.search(line)
    ]
    assert offenders == []
