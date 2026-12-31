import hashlib
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import ExitStack
from datetime import datetime
from enum import StrEnum
from pathlib import Path


class HashType(StrEnum):
    MD5 = "md5"
    SHA256 = "sha256"


CHUNK_BYTES = 1 << 16
BIG_CHUNK_BYTES = 4 << 20
CHUNKS_AHEAD = 2
BIG_FILE_BYTES = 16 << 20
"""From this size, handing pieces to other threads costs less than it saves."""


def compute_hash(path: Path, algorithm: HashType) -> str:
    """Compute the hash of a file using the specified algorithm."""
    return compute_hashes(path, [algorithm])[algorithm]


def compute_hashes(
    path: Path, algorithms: list[HashType], *, on_read: Callable[[int], None] | None = None
) -> dict[HashType, str]:
    """Compute multiple hashes of a file in a single read pass, a piece at a time.

    Args:
        path: The file.
        algorithms: The hashes to compute. Those of a big file run side by side, while its next piece is read.
        on_read: Called with the size of each piece read.
    """
    hash_funcs = {algorithm: hashlib.new(algorithm) for algorithm in algorithms}
    with path.open("rb", buffering=0) as f, ExitStack() as stack:
        if path.stat().st_size > BIG_FILE_BYTES:
            # one thread per hash: a shared pool may give both to the same one
            pools = [stack.enter_context(ThreadPoolExecutor(1)) for _ in hash_funcs]
            hashing: deque[list[Future[None]]] = deque()
            while chunk := f.read(BIG_CHUNK_BYTES):
                if len(hashing) == CHUNKS_AHEAD:
                    wait(hashing.popleft())
                hashing.append(
                    [
                        pool.submit(hash_func.update, chunk)
                        for pool, hash_func in zip(pools, hash_funcs.values(), strict=True)
                    ]
                )
                if on_read:
                    on_read(len(chunk))
        else:
            while chunk := f.read(CHUNK_BYTES):
                for hash_func in hash_funcs.values():
                    hash_func.update(chunk)
                if on_read:
                    on_read(len(chunk))
    return {algorithm: hash_func.hexdigest() for algorithm, hash_func in hash_funcs.items()}


def convert_st_time_to_datetime(st_time: float) -> datetime:
    """Convert a st_time (float) to a datetime object."""
    return datetime.fromtimestamp(st_time)


def suffixed_path(path: Path, suffix: str, links_dir: Path) -> Path:
    """`path`, or a symlink to it in `links_dir` ending in `suffix`, for readers that type files by extension.

    Blobs are named by their hash alone; a reader such as xberg that picks its parser from the
    extension gets a link that carries one. No bytes are copied.

    Args:
        path: The file's local path.
        suffix: The extension the reader needs, with its dot (e.g. `.pdf`).
        links_dir: A scratch directory the caller removes when done.
    """
    if path.suffix or not suffix:
        return path
    link = links_dir / f"{path.name}{suffix}"
    if not link.is_symlink():
        link.symlink_to(path)
    return link
