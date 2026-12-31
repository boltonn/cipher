"""A big file's hashes are computed side by side, and must be the same ones."""

import hashlib
from pathlib import Path

import pytest

from cipher.utils.io import BIG_FILE_BYTES, HashType, compute_hashes


@pytest.mark.parametrize("size", [0, 100_000, BIG_FILE_BYTES + 12_345])
def test_hashes_of_small_and_big_files(tmp_path: Path, size: int):
    data = bytes(range(251)) * (size // 251 + 1)
    path = tmp_path / "file"
    path.write_bytes(data[:size])
    read: list[int] = []
    hashes = compute_hashes(path, [HashType.MD5, HashType.SHA256], on_read=read.append)
    assert hashes[HashType.MD5] == hashlib.md5(data[:size]).hexdigest()
    assert hashes[HashType.SHA256] == hashlib.sha256(data[:size]).hexdigest()
    assert sum(read) == size
