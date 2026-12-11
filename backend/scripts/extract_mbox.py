#!/usr/bin/env python3
"""Mbox parser.

Split an mbox into .eml files using a threaded writer pool
with a live progress bar.
"""

from __future__ import annotations

import argparse
import mailbox
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tqdm import tqdm


def write_eml(data: bytes, output_path: Path) -> None:
    """Write raw email bytes to disk.

    Args:
        data: Raw RFC 822 message bytes.
        output_path: Destination file path.
    """
    with output_path.open("wb") as f:
        f.write(data)


def iter_mbox_bytes(mbox_path: Path) -> Iterable[bytes]:
    """Lazily yield raw message bytes from an mbox.

    Args:
        mbox_path: Path to the mbox file.

    Yields:
        Raw message bytes.
    """
    mbox = mailbox.mbox(mbox_path, factory=None, create=False)
    try:
        for msg in mbox:
            yield msg.as_bytes(unixfrom=True)
    finally:
        mbox.close()


def split_mbox_threaded(
    mbox_path: Path,
    output_dir: Path,
    workers: int = 4,
    max_in_flight: int = 1000,
) -> int:
    """Split mbox using a single reader + threaded writers.

    Args:
        mbox_path: Input mbox file.
        output_dir: Output directory.
        workers: Number of writer threads.
        max_in_flight: Max queued tasks to limit memory usage.

    Returns:
        Number of messages processed.
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    count = 0
    futures = []

    with ThreadPoolExecutor(max_workers=workers) as executor, tqdm(unit="msg") as pbar:
        for count, data in enumerate(iter_mbox_bytes(mbox_path), start=1):
            path = output_dir / f"{count:08d}.eml"

            futures.append(executor.submit(write_eml, data, path))

            # backpressure: don't queue unlimited work
            if len(futures) >= max_in_flight:
                futures[0].result()
                futures.pop(0)
                pbar.update(1)

        # drain remaining futures
        for f in futures:
            f.result()
            pbar.update(1)

    return count


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description="Split mbox into .eml files (threaded).")
    parser.add_argument("mbox", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=4)

    args = parser.parse_args()

    total = split_mbox_threaded(args.mbox, args.output, args.workers)
    print(f"Exported {total} messages")


if __name__ == "__main__":
    main()
