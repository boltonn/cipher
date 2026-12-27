#!/usr/bin/env python3
"""Per-route API latency from the request log: which page queries miss the one-second goal.

Reads the `Request completed: GET <url> - <status> (<ms>ms)` lines the logging middleware writes, groups them
by route (ids and hashes become `{id}`; query values are dropped, keys kept), and prints count, median, p95,
max and the share over the goal, slowest first. Real browsing gives the real requests, parameters included.

Usage:
    uv run python scripts/benchmarks/request_latency.py LOG [--since "2026-12-22 18:00"] [--goal-ms 1000]
"""

from __future__ import annotations

import argparse
import re
import statistics
from collections import defaultdict
from urllib.parse import parse_qsl, urlsplit

_LINE = re.compile(
    r"^(?P<when>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\.\d+ .*Request completed: (?P<method>[A-Z]+) (?P<url>\S+) - "
    r"(?P<status>\d+) \((?P<ms>[\d.]+)ms\)"
)
_ID = re.compile(r"^(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32,64}|\d+)$")


def route(url: str) -> str:
    """`/api/entities/<uuid>/selectors?page=1&limit=5` -> `/api/entities/{id}/selectors?limit&page`."""
    parts = urlsplit(url)
    path = "/".join("{id}" if _ID.match(piece) else piece for piece in parts.path.split("/"))
    keys = sorted({key for key, _ in parse_qsl(parts.query, keep_blank_values=True) if not key.endswith("_")})
    return path + ("?" + "&".join(keys) if keys else "")


def main() -> None:
    """Print the per-route latency table."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("log")
    parser.add_argument("--since", default="", help="only requests at or after this time (YYYY-MM-DD HH:MM)")
    parser.add_argument("--goal-ms", type=float, default=1000.0)
    parser.add_argument("--top", type=int, default=40)
    args = parser.parse_args()

    timings: dict[str, list[float]] = defaultdict(list)
    with open(args.log, errors="replace") as log:
        for line in log:
            match = _LINE.match(line)
            if not match or match["method"] != "GET" or match["when"] < args.since or match["status"] != "200":
                continue
            timings[route(match["url"])].append(float(match["ms"]))

    rows = []
    for name, ms in timings.items():
        ms.sort()
        p95 = ms[min(len(ms) - 1, round(0.95 * (len(ms) - 1)))]
        slow = sum(m > args.goal_ms for m in ms) / len(ms)
        rows.append((p95, name, len(ms), statistics.median(ms), ms[-1], slow))
    rows.sort(reverse=True)
    total = sum(len(ms) for ms in timings.values())
    over = sum(m > args.goal_ms for ms in timings.values() for m in ms)
    print(f"{total:,} GET requests, {over:,} over {args.goal_ms:.0f} ms ({over / max(total, 1):.1%})\n")
    print(f"{'p95 ms':>8} {'median':>8} {'max':>8} {'n':>5} {'>goal':>6}  route")
    for p95, name, n, median, worst, slow in rows[: args.top]:
        print(f"{p95:8.0f} {median:8.0f} {worst:8.0f} {n:5d} {slow:6.0%}  {name[:150]}")


if __name__ == "__main__":
    main()
