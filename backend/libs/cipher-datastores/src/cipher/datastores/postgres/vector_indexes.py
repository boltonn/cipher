"""Per-dataset partial vector indexes, and how a filtered nearest-neighbour search picks its path.

A kNN search inside a filter has three ways to go, chosen per query (`vector_path`):

- **exact** -- the filter leaves at most `EXACT_SCAN_LIMIT` rows: rank them all by the
  exact distance (no index; perfect recall, a few ms per thousand rows);
- **partial** -- every dataset in scope has its own partial HNSW index (`cipher vector-indexes`): walk those,
  each `WHERE dataset_ids @> ARRAY['<dataset>']`, so the graph holds only rows the filter wants;
- **shared** -- the one HNSW index over every row, with iterative scan walking on until enough rows pass.

Partial indexes are worth their build only for datasets above the exact-scan size, so the maintenance
command builds them there and drops the rest. A dataset id is written into the index predicate (and the
query) as a literal, which Postgres needs to match a partial index.
"""

import hashlib
import re
from collections.abc import Sequence
from enum import StrEnum

from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from tqdm import tqdm

from cipher.datastores.postgres.index_progress import execute_with_index_progress
from cipher.datastores.postgres.tables.chunk import CHUNK_EMBEDDING_DIMENSION
from cipher.datastores.postgres.tables.image import IMAGE_EMBEDDING_DIMENSION
from cipher.datastores.vector_search import EXACT_SCAN_LIMIT

VECTOR_TABLES = {"chunk": CHUNK_EMBEDDING_DIMENSION, "image": IMAGE_EMBEDDING_DIMENSION}
_SAFE_VALUE = re.compile(r"^[\w.:-]+$")
_PREDICATE_VALUE = re.compile(r"ARRAY\['([^']+)'")


class VectorPath(StrEnum):
    """How a filtered nearest-neighbour search runs."""

    EXACT = "exact"
    PARTIAL = "partial"
    SHARED = "shared"


def text_array_literal(values: Sequence[str]) -> str:
    """`ARRAY['a','b']::text[]` for ids (letters, digits, `-_.:` only), for predicates a partial index must match."""
    for value in values:
        if not _SAFE_VALUE.match(value):
            raise ValueError(f"Not an id: {value!r}")
    return "ARRAY[" + ",".join(f"'{value}'" for value in values) + "]::text[]"


def partial_index_name(table: str, dataset_id: str) -> str:
    """The partial vector index of `table` for one dataset."""
    return f"ix_{table}_embedding_bq_{hashlib.md5(dataset_id.encode()).hexdigest()[:12]}"


async def partial_indexed(session: AsyncSession, *, table: str, dataset_ids: Sequence[str]) -> set[str]:
    """The datasets among `dataset_ids` that have a partial vector index on `table`."""
    names = {partial_index_name(table, dataset_id): dataset_id for dataset_id in dataset_ids}
    if not names:
        return set()
    rows = await session.execute(
        text("SELECT indexname FROM pg_indexes WHERE tablename = :t AND indexname = ANY(cast(:n AS text[]))"),
        {"t": table, "n": list(names)},
    )
    return {names[name] for name in rows.scalars().all()}


async def vector_path(
    session: AsyncSession,
    *,
    table: str,
    scope_sql: str,
    params: dict,
    dataset_ids: Sequence[str],
    exact_limit: int = EXACT_SCAN_LIMIT,
) -> VectorPath:
    """Pick the path for a search over `table` rows (alias `c`) passing `scope_sql`. Counts at most `exact_limit + 1`."""
    count = (
        await session.execute(
            text(
                f"SELECT count(*) FROM (SELECT 1 FROM {table} c WHERE {scope_sql} AND c.embedding IS NOT NULL "
                "LIMIT :exact_limit_plus_one) n"
            ),
            {**params, "exact_limit_plus_one": exact_limit + 1},
        )
    ).scalar_one()
    if count <= exact_limit:
        return VectorPath.EXACT
    if dataset_ids and len(await partial_indexed(session, table=table, dataset_ids=dataset_ids)) == len(
        set(dataset_ids)
    ):
        return VectorPath.PARTIAL
    return VectorPath.SHARED


async def sync_vector_indexes(
    engine: AsyncEngine,
    *,
    table: str,
    min_rows: int = EXACT_SCAN_LIMIT,
    dry_run: bool = False,
    dataset_id: str | None = None,
) -> dict[str, list[str]]:
    """Build a partial vector index for each dataset with more than `min_rows` embedded rows; drop the others.

    Builds `CONCURRENTLY` (searches keep running). With `dataset_id`, only that dataset's index is built or
    dropped (what an embed step runs at its end). Returns the dataset ids `created` / `dropped`.
    """
    dims = VECTOR_TABLES[table]
    scope = f" AND dataset_ids @> {text_array_literal([dataset_id])}" if dataset_id else ""
    async with engine.connect() as connection:
        sizes: dict[str, int] = {
            row_dataset_id: size
            for row_dataset_id, size in (
                await connection.execute(
                    text(
                        f"SELECT d, count(*) FROM {table}, unnest(dataset_ids) d "
                        f"WHERE embedding IS NOT NULL{scope} GROUP BY d"
                    )
                )
            ).all()
        }
        existing = {
            match.group(1): name
            for name, definition in (
                await connection.execute(
                    text("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = :t AND indexname LIKE :p"),
                    {"t": table, "p": f"ix_{table}_embedding_bq_%"},
                )
            ).all()
            if (match := _PREDICATE_VALUE.search(definition))
        }
    in_scope = {dataset_id} if dataset_id else set(existing) | set(sizes)
    wanted = {row_dataset_id for row_dataset_id, size in sizes.items() if size > min_rows} & in_scope
    created = sorted(wanted - set(existing))
    dropped = sorted((set(existing) & in_scope) - wanted)
    if dry_run:
        return {"created": created, "dropped": dropped}
    async with engine.connect() as connection:
        autocommit = await connection.execution_options(isolation_level="AUTOCOMMIT")
        for dropped_id in dropped:
            await autocommit.execute(text(f"DROP INDEX CONCURRENTLY IF EXISTS {existing[dropped_id]}"))
        for created_id in tqdm(created, desc=f"Building {table} vector indexes", unit=" index"):
            logger.info(f"Building the {table} vector index of dataset {created_id} ({sizes[created_id]} rows)")
            await execute_with_index_progress(
                autocommit,
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {partial_index_name(table, created_id)} ON {table} "
                f"USING hnsw ((binary_quantize(embedding)::bit({dims})) bit_hamming_ops) "
                f"WITH (m = 16, ef_construction = 64) WHERE dataset_ids @> {text_array_literal([created_id])}",
                desc=f"  {sizes[created_id]:,} rows",
            )
    return {"created": created, "dropped": dropped}
