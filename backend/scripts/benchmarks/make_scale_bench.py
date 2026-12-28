#!/usr/bin/env python3
"""Build synthetic datasets for the global-search scale benchmark (docs/search.md §10.3).

Copies a real source dataset's files, chunks (with embeddings) and mentions
under new ids into:

- `scale-bench-10x (synthetic)`: `--copies` full copies of the source.
- `scale-bench-small-NN (synthetic)`: `--small` datasets of `--small-files`
  random source files each, so dataset filters are highly selective.

Texts are shared by every copy of them (docs/proposals/shared-content.md), so each bench copy gets its own
texts (ids suffixed) to grow the chunk table like new data would. Image files get a `bench:` sha256 prefix and their `image` rows are copied too,
so the image index grows. Mentions keep pointing at the shared entity graph.
The chunk search indexes (HNSW / BM25 / tsvector) are dropped for the copy and
rebuilt once at the end -- row-by-row index upkeep made one full copy take
over 12 minutes. Search over *every* dataset is unavailable while that runs.
Re-running drops and rebuilds; `--drop` only removes. Everything cascades from
the dataset row except copied `image` rows, which are deleted by prefix.

Usage:
    uv run python scripts/benchmarks/make_scale_bench.py --source rag --copies 10 --small 50
    uv run python scripts/benchmarks/make_scale_bench.py --drop
"""

from __future__ import annotations

import argparse
import asyncio
import time

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from cipher.api.settings import Settings
from cipher.datastores.postgres.repositories.chunk_retrieval import PostgresChunkRetrievalRepository
from cipher.datastores.postgres.repositories.dataset import PostgresDatasetRepository
from cipher.datastores.postgres.utils import affected_rows
from cipher.schemas.ingestion.dataset import DatasetCreate

BENCH_PREFIX = "scale-bench-"
BENCH_SUFFIX = " (synthetic)"
IMAGE_PREFIX = "bench:"

_FILE_OVERRIDES = {
    "id": "f.id || :s",
    "dataset_id": ":ds",
    "uri": "f.uri || :s",
    "sha256": f"CASE WHEN f.filetype_group = 'image' THEN '{IMAGE_PREFIX}' || :s || ':' || f.sha256 ELSE f.sha256 END",
    "parent_id": "CASE WHEN parent.id IS NOT NULL THEN f.parent_id || :s END",
    "text_id": "CASE WHEN f.text_id IS NOT NULL THEN f.text_id || :s END",
}
_IN_DATASET = "ARRAY[CAST(:ds AS text)]"
_TEXT_OVERRIDES = {"id": "t.id || :s", "dataset_ids": _IN_DATASET}
_CHUNK_OVERRIDES = {"id": "c.id || :s", "text_id": "c.text_id || :s", "dataset_ids": _IN_DATASET}
_MENTION_OVERRIDES = {
    "id": "m.id || :s",
    "dataset_ids": _IN_DATASET,
    "chunk_id": "CASE WHEN copied.id IS NOT NULL THEN m.chunk_id || :s END",
    "file_id": "CASE WHEN m.file_id IS NOT NULL THEN m.file_id || :s END",
    # a text span's text, or a header's own file, is copied under the suffix too
    "mentioned_id": "CASE WHEN m.mentioned_type = 'EXTRACTED_TEXT' OR m.mentioned_id = m.file_id "
    "THEN m.mentioned_id || :s ELSE m.mentioned_id END",
}
_IMAGE_OVERRIDES = {"id": f"'{IMAGE_PREFIX}' || :s || ':' || i.id"}


async def _columns(session: AsyncSession, table: str) -> list[str]:
    rows = await session.execute(
        text("SELECT column_name FROM information_schema.columns WHERE table_name = :t ORDER BY ordinal_position"),
        {"t": table},
    )
    return [row[0] for row in rows]


async def _copy(
    session: AsyncSession,
    table: str,
    alias: str,
    overrides: dict[str, str],
    where: str,
    params: dict,
    joins: str = "",
):
    columns = await _columns(session, table)
    select_list = ", ".join(overrides.get(col, f"{alias}.{col}") for col in columns)
    quoted = ", ".join(f'"{col}"' for col in columns)
    sql = f'INSERT INTO "{table}" ({quoted}) SELECT {select_list} FROM "{table}" {alias} {joins} WHERE {where}'
    if table == "image":
        sql += " ON CONFLICT DO NOTHING"
    result = await session.execute(text(sql), params)
    return affected_rows(result)


async def _copy_files(session: AsyncSession, dataset_id: str, suffix: str) -> dict[str, int]:
    """Copy every file in `bench_src` (and its chunks, mentions, images) into `dataset_id` under `suffix`."""
    params = {"ds": dataset_id, "s": suffix}
    in_src = "EXISTS (SELECT 1 FROM bench_src b WHERE b.id = {alias}.{col})"
    in_texts = "EXISTS (SELECT 1 FROM bench_texts b WHERE b.id = {alias}.{col})"
    return {
        "texts": await _copy(
            session, "extracted_text", "t", _TEXT_OVERRIDES, in_texts.format(alias="t", col="id"), params
        ),
        "files": await _copy(
            session,
            "file",
            "f",
            _FILE_OVERRIDES,
            in_src.format(alias="f", col="id"),
            params,
            joins="LEFT JOIN bench_src parent ON parent.id = f.parent_id",
        ),
        "images": await _copy(
            session,
            "image",
            "i",
            _IMAGE_OVERRIDES,
            "i.id IN (SELECT f.sha256 FROM file f JOIN bench_src b ON b.id = f.id WHERE f.filetype_group = 'image')",
            params,
        ),
        "chunks": await _copy(
            session, "chunk", "c", _CHUNK_OVERRIDES, in_texts.format(alias="c", col="text_id"), params
        ),
        "mentions": await _copy(
            session,
            "mention",
            "m",
            _MENTION_OVERRIDES,
            f"({in_src.format(alias='m', col='file_id')} OR "
            f"(m.file_id IS NULL AND {in_texts.format(alias='m', col='mentioned_id')}))",
            params,
            joins="LEFT JOIN bench_chunks copied ON copied.id = m.chunk_id",
        ),
    }


async def drop_bench(session: AsyncSession) -> None:
    """Delete every bench dataset (cascades) and the copied image rows."""
    deleted = await session.execute(
        text("DELETE FROM dataset WHERE name LIKE :p AND name LIKE :s RETURNING name"),
        {"p": f"{BENCH_PREFIX}%", "s": f"%{BENCH_SUFFIX}"},
    )
    images = await session.execute(text("DELETE FROM image WHERE id LIKE :p"), {"p": f"{IMAGE_PREFIX}%"})
    await session.commit()
    print(f"dropped {len(deleted.all())} datasets, {affected_rows(images)} images")


async def build_dataset(
    session: AsyncSession, name: str, source_id: str, copies: int, sample: int | None, seed: float
) -> None:
    """Create `name` and fill it with `copies` copies of the source (or a `sample`-file subset)."""
    started = time.perf_counter()
    dataset = await PostgresDatasetRepository(session=session).add_dataset(
        DatasetCreate(name=name, description="Synthetic copy of real data for the global-search scale benchmark")
    )
    await session.commit()
    await session.execute(text("DROP TABLE IF EXISTS bench_src"))
    await session.execute(text("DROP TABLE IF EXISTS bench_chunks"))
    await session.execute(text("DROP TABLE IF EXISTS bench_texts"))
    if sample:
        await session.execute(text("SELECT setseed(:seed)"), {"seed": seed})
        await session.execute(
            text(
                "CREATE TEMP TABLE bench_src AS SELECT id FROM file WHERE dataset_id = :src ORDER BY random() LIMIT :n"
            ),
            {"src": source_id, "n": sample},
        )
    else:
        await session.execute(
            text("CREATE TEMP TABLE bench_src AS SELECT id FROM file WHERE dataset_id = :src"), {"src": source_id}
        )
    # Indexed membership tables: an `IN (subquery)` larger than work_mem degrades to a per-row rescan.
    await session.execute(text("ALTER TABLE bench_src ADD PRIMARY KEY (id)"))
    await session.execute(
        text(
            "CREATE TEMP TABLE bench_texts AS SELECT DISTINCT f.text_id AS id FROM file f "
            "JOIN bench_src b ON b.id = f.id WHERE f.text_id IS NOT NULL"
        )
    )
    await session.execute(text("ALTER TABLE bench_texts ADD PRIMARY KEY (id)"))
    await session.execute(
        text("CREATE TEMP TABLE bench_chunks AS SELECT c.id FROM chunk c JOIN bench_texts b ON b.id = c.text_id")
    )
    await session.execute(text("ALTER TABLE bench_chunks ADD PRIMARY KEY (id)"))
    await session.execute(text("ANALYZE bench_texts"))
    await session.execute(text("ANALYZE bench_src"))
    await session.execute(text("ANALYZE bench_chunks"))
    totals: dict[str, int] = {}
    for copy in range(copies):
        counts = await _copy_files(session, dataset.id, f":b{dataset.id[:8]}{copy}")
        await session.commit()
        totals = {key: totals.get(key, 0) + value for key, value in counts.items()}
        print(f"  {name} copy {copy + 1}/{copies}: {counts} ({time.perf_counter() - started:.0f}s)", flush=True)
    print(f"{name}: {totals} in {time.perf_counter() - started:.0f}s", flush=True)


async def main() -> None:
    """Drop, then rebuild the bench datasets unless `--drop`."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default="rag", help="Source dataset name")
    parser.add_argument("--copies", type=int, default=10, help="Full copies in the big dataset (0 to skip)")
    parser.add_argument("--small", type=int, default=50, help="Number of small datasets")
    parser.add_argument("--small-files", type=int, default=300, help="Files per small dataset")
    parser.add_argument("--drop", action="store_true", help="Only remove the bench datasets")
    parser.add_argument("--index-memory", default="6GB", help="maintenance_work_mem for the chunk index rebuild")
    args = parser.parse_args()

    pg = Settings().postgres
    if pg is None:
        raise SystemExit("Postgres is not configured (POSTGRES__* settings)")
    engine = create_async_engine(f"postgresql+asyncpg://{pg.username}:{pg.password}@{pg.host}:{pg.port}/{pg.database}")
    async with AsyncSession(engine, expire_on_commit=False) as session:
        await drop_bench(session)
        if args.drop:
            return
        source_id = (
            await session.execute(text("SELECT id FROM dataset WHERE name = :n"), {"n": args.source})
        ).scalar_one()
        chunks = PostgresChunkRetrievalRepository(session=session)
        await chunks.drop_search_indexes()
        await session.commit()
        try:
            for index in range(args.small):
                name = f"{BENCH_PREFIX}small-{index + 1:02d}{BENCH_SUFFIX}"
                await build_dataset(
                    session, name, source_id, copies=1, sample=args.small_files, seed=index / args.small
                )
            if args.copies:
                name = f"{BENCH_PREFIX}{args.copies}x{BENCH_SUFFIX}"
                await build_dataset(session, name, source_id, copies=args.copies, sample=None, seed=0)
        finally:
            await session.rollback()
            started = time.perf_counter()
            # Single-threaded so the HNSW graph lives in local memory, not the container's 1 GB /dev/shm.
            await session.execute(text(f"SET maintenance_work_mem = '{args.index_memory}'"))
            await session.execute(text("SET max_parallel_maintenance_workers = 0"))
            await chunks.ensure_schema()
            await session.commit()
            print(f"rebuilt chunk search indexes in {time.perf_counter() - started:.0f}s", flush=True)
        for table in ("file", "chunk", "mention", "image"):
            await session.execute(text(f"ANALYZE {table}"))
        await session.commit()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
