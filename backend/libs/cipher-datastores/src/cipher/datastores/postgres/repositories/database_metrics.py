"""Database metrics repository - table sizes and an estimated per-dataset breakdown."""

from collections import defaultdict

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.schemas.ingestion.database_metrics import (
    DatabaseMetrics,
    DatasetDatabaseUsage,
    DatasetTableUsage,
    TableMetrics,
    TableScope,
)

_TABLES_SQL = text("""
    SELECT c.relname,
           pg_total_relation_size(c.oid),
           pg_indexes_size(c.oid),
           c.reltuples::bigint,
           bool_or(a.attname = 'dataset_ids'),
           bool_or(a.attname = 'dataset_id'),
           bool_or(a.attname = 'file_id'),
           bool_or(a.attname = 'dataset_ids' AND a.atttypid = 'jsonb'::regtype)
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    LEFT JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
    GROUP BY c.oid, c.relname
    ORDER BY pg_total_relation_size(c.oid) DESC
""")


# Tables estimated past this many rows have their per-dataset rows estimated from a sample of their pages
# (exact counts took ~15 s on a 14M-row table); a dataset seen fewer than `MIN_SAMPLED_ROWS` times there
# is counted exactly instead, through its index, which is quick because it has few rows.
SAMPLE_ABOVE_ROWS = 200_000
SAMPLE_PERCENT = 1
MIN_SAMPLED_ROWS = 200


def _scope(*, has_dataset_ids: bool, has_dataset_id: bool, has_file_id: bool) -> TableScope:
    if has_dataset_ids:
        return TableScope.DATASETS
    if has_dataset_id:
        return TableScope.DATASET
    return TableScope.FILE if has_file_id else TableScope.SHARED


class PostgresDatabaseMetricsRepository:
    """Read-only Postgres size metrics, overall and per dataset."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self._jsonb_dataset_ids: set[str] = set()

    async def _tables(self) -> list[TableMetrics]:
        tables = (await self.session.execute(_TABLES_SQL)).all()
        self._jsonb_dataset_ids = {table[0] for table in tables if table[7]}
        return [
            TableMetrics(
                name=name,
                scope=_scope(has_dataset_ids=has_dataset_ids, has_dataset_id=has_dataset_id, has_file_id=has_file_id),
                total_bytes=total,
                index_bytes=indexes,
                row_count=rows if rows >= 0 else None,
            )
            for name, total, indexes, rows, has_dataset_ids, has_dataset_id, has_file_id, _ in tables
        ]

    async def _dataset_row_counts(self, table: TableMetrics, dataset_id: str | None) -> tuple[dict[str, int], int]:
        """Rows per dataset in one attributable table (only `dataset_id` when given), plus the table's row count.

        Exact for tables up to `SAMPLE_ABOVE_ROWS`; past that, estimated from a sample (see `SAMPLE_ABOVE_ROWS`).
        """
        expand = "jsonb_array_elements_text" if table.name in self._jsonb_dataset_ids else "unnest"
        dataset_column, join = {
            TableScope.DATASETS: ("d", f"CROSS JOIN {expand}(t.dataset_ids) d"),
            TableScope.DATASET: ("t.dataset_id", ""),
        }.get(table.scope, ("f.dataset_id", "JOIN file f ON f.id = t.file_id"))
        if (table.row_count or 0) > SAMPLE_ABOVE_ROWS:
            return await self._sampled_row_counts(
                table, dataset_id=dataset_id, dataset_column=dataset_column, join=join
            )
        where = "" if dataset_id is None else f"WHERE {dataset_column} = :dataset_id"
        statement = text(f'SELECT {dataset_column}, count(*) FROM "{table.name}" t {join} {where} GROUP BY 1')
        rows = (await self.session.execute(statement, {"dataset_id": dataset_id})).all()
        total = (await self.session.execute(text(f'SELECT count(*) FROM "{table.name}"'))).scalar_one()
        return {key: count for key, count in rows if key is not None}, total

    async def _sampled_row_counts(
        self, table: TableMetrics, *, dataset_id: str | None, dataset_column: str, join: str
    ) -> tuple[dict[str, int], int]:
        """Rows per dataset scaled up from a sample of the table's pages; thinly sampled datasets counted exactly."""
        sample = f'"{table.name}" t TABLESAMPLE SYSTEM ({SAMPLE_PERCENT}) REPEATABLE (0)'
        rows = (
            await self.session.execute(text(f"SELECT {dataset_column}, count(*) FROM {sample} {join} GROUP BY 1"))
        ).all()
        sampled = (await self.session.execute(text(f"SELECT count(*) FROM {sample}"))).scalar_one()
        total = table.row_count or 0  # Postgres's own estimate: a dataset's share of the sample is scaled to it
        scale = total / max(sampled, 1)
        counts = {key: round(count * scale) for key, count in rows if key is not None and count >= MIN_SAMPLED_ROWS}
        wanted = (
            [dataset_id]
            if dataset_id is not None
            else list((await self.session.scalars(text("SELECT id FROM dataset"))).all())
        )
        for key in wanted:
            if key not in counts and (count := await self._exact_dataset_rows(table, dataset_id=key)):
                counts[key] = count
        if dataset_id is not None:
            counts = {key: count for key, count in counts.items() if key == dataset_id}
        return counts, total

    async def _exact_dataset_rows(self, table: TableMetrics, *, dataset_id: str) -> int:
        """One dataset's rows in a table, through the index on its dataset column."""
        if table.scope == TableScope.DATASETS:
            matches = "t.dataset_ids ? :d" if table.name in self._jsonb_dataset_ids else "t.dataset_ids @> ARRAY[:d]"
            statement = f'SELECT count(*) FROM "{table.name}" t WHERE {matches}'
        elif table.scope == TableScope.DATASET:
            statement = f'SELECT count(*) FROM "{table.name}" t WHERE t.dataset_id = :d'
        else:
            statement = f'SELECT count(*) FROM "{table.name}" t JOIN file f ON f.id = t.file_id WHERE f.dataset_id = :d'
        return (await self.session.execute(text(statement), {"d": dataset_id})).scalar_one()

    async def _dataset_usage(self, tables: list[TableMetrics], dataset_id: str | None) -> list[DatasetDatabaseUsage]:
        usage: dict[str, list[DatasetTableUsage]] = defaultdict(list)
        for table in tables:
            if table.scope == TableScope.SHARED:
                continue
            counts, total = await self._dataset_row_counts(table=table, dataset_id=dataset_id)
            for key, count in counts.items():
                share = count / max(total, 1)
                usage[key].append(
                    DatasetTableUsage(
                        table_name=table.name,
                        row_count=count,
                        estimated_bytes=round(table.total_bytes * share),
                        estimated_index_bytes=round(table.index_bytes * share),
                    )
                )
        rows = await self.session.execute(
            text("SELECT id, name FROM dataset WHERE id IN :ids").bindparams(bindparam("ids", expanding=True)),
            {"ids": list(usage) or [""]},
        )
        names = {dataset_id: name for dataset_id, name in rows.all()}
        datasets = [
            DatasetDatabaseUsage(
                dataset_id=key,
                dataset_name=names.get(key, key),
                row_count=sum(table.row_count for table in table_usage),
                estimated_bytes=sum(table.estimated_bytes for table in table_usage),
                estimated_index_bytes=sum(table.estimated_index_bytes for table in table_usage),
                tables=sorted(table_usage, key=lambda table: table.estimated_bytes, reverse=True),
            )
            for key, table_usage in usage.items()
        ]
        return sorted(datasets, key=lambda dataset: dataset.estimated_bytes, reverse=True)

    async def get_metrics(self) -> DatabaseMetrics:
        """Database size, every table's footprint, and each dataset's estimated share."""
        size = (await self.session.execute(text("SELECT pg_database_size(current_database())"))).scalar_one()
        tables = await self._tables()
        return DatabaseMetrics(
            database_size_bytes=size, tables=tables, datasets=await self._dataset_usage(tables=tables, dataset_id=None)
        )

    async def installed_extensions(self, names: list[str]) -> list[str]:
        """Which of these Postgres extensions are installed, sorted."""
        rows = await self.session.execute(
            text("SELECT extname FROM pg_extension WHERE extname = ANY(:names)"), {"names": names}
        )
        return sorted(row[0] for row in rows)

    async def get_dataset_usage(self, dataset_id: str) -> DatasetDatabaseUsage | None:
        """One dataset's estimated share of each table; None if the dataset doesn't exist."""
        dataset = await self.session.get(DatasetTable, dataset_id)
        if dataset is None:
            return None
        datasets = await self._dataset_usage(tables=await self._tables(), dataset_id=dataset_id)
        return (
            datasets[0]
            if datasets
            else DatasetDatabaseUsage(
                dataset_id=dataset_id,
                dataset_name=dataset.name,
                row_count=0,
                estimated_bytes=0,
                estimated_index_bytes=0,
            )
        )
