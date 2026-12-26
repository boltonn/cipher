"""Table mappings on Elasticsearch: the mappings list, a mapping's page and a table's mappings.

Each document is the `TableMappingRecord` Postgres returns, plus `search`: the files using it (with
emit status) and its summary. Documents are built by the Postgres repository itself, so both
backends agree by construction. A table's sheets are read from `cipher-files`.
"""

from typing import override

from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.table_mapping import TableMappingRepository, mapping_summary
from cipher.datastores.elasticsearch.indices import FILES, TABLE_MAPPINGS
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    get_source,
    search_page,
    terms,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.postgres.repositories.table_mapping import PostgresTableMappingRepository
from cipher.datastores.registry import planned
from cipher.schemas.ingestion.table_mapping import (
    TableMapping,
    TableMappingDetail,
    TableMappingFile,
    TableMappingFileStatus,
    TableMappingRecord,
    TableMappingSummary,
    TableView,
)
from elasticsearch import AsyncElasticsearch


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:

    repository = PostgresTableMappingRepository(session=session)
    docs = []
    for mapping_id in ids:
        record = await repository.get(mapping_id)
        if record is None:
            continue
        files = await repository.files(record)
        summary = mapping_summary(
            record,
            file_count=len({f.file_id for f in files}),
            rows_estimate=sum(f.rows_estimate or 0 for f in files),
            emitted_file_count=len({f.file_id for f in files if f.status == TableMappingFileStatus.EMITTED}),
        )
        docs.append(
            (
                record.id,
                document(
                    record,
                    files=[f.model_dump(mode="json") for f in files],
                    summary=summary.model_dump(mode="json"),
                ),
            )
        )
    return docs


_BY_FILE = """
SELECT m.id FROM table_mapping m
JOIN file f ON f.dataset_id = m.dataset_id
 AND f.table_sheets @> jsonb_build_array(jsonb_build_object('fingerprint', m.fingerprint))
"""

TABLE_MAPPING_PROJECTION = Projection(
    spec=TABLE_MAPPINGS,
    repository="table_mapping",
    build=_build,
    all_ids_sql="SELECT id FROM table_mapping",
    dataset_ids_sql="SELECT id FROM table_mapping WHERE dataset_id = :dataset_id",
    changed_sql=(
        "SELECT id FROM table_mapping WHERE date_updated > :since",
        _BY_FILE + "WHERE f.date_updated > :since",
        _BY_FILE + "JOIN enrichment e ON e.enrichable_id = f.id AND e.enrichable_type = 'FILE' "
        "AND e.enrichment_type = 'TABLE_EXTRACTION' WHERE e.date_updated > :since",
    ),
    tables=frozenset({"table_mapping", "file", "enrichment"}),
)


def _detail(source: dict) -> TableMappingDetail:
    return TableMappingDetail(
        **from_source(source, TableMappingRecord).model_dump(),
        files=[TableMappingFile.model_validate(f) for f in source["search"]["files"]],
    )


class ElasticsearchTableMappingRepository(TableMappingRepository):
    """Table-mapping reads over `cipher-table-mappings` (and `cipher-files` for a table's sheets)."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = TABLE_MAPPINGS.alias

    @override
    async def detail(self, mapping_id: str) -> TableMappingDetail | None:
        source = await get_source(self.client, self.index, mapping_id, excludes=["search.summary"])
        return _detail(source) if source else None

    @override
    async def for_table(
        self, sha256: str, *, dataset_ids: list[str] | None, dataset_id: str | None = None
    ) -> TableView | None:

        response = await self.client.search(
            index=FILES.alias,
            query=bool_query(filters=[{"term": {"sha256": sha256}}, *terms("dataset_id", dataset_ids)]),
            sort=[{"search.has_table_sheets": "desc"}, {"filename": "asc"}, {"id": "asc"}],
            size=10_000,
            source_includes=["id", "filename", "dataset_id", "search.table_sheets"],
        )
        rows = [hit["_source"] for hit in response["hits"]["hits"]]
        row = next((r for r in rows if r["dataset_id"] == dataset_id), rows[0] if rows else None)
        if row is None:
            return None
        mappings = []
        for sheet in row["search"]["table_sheets"] or []:
            found = await self.client.search(
                index=self.index,
                query=bool_query(
                    filters=[
                        {"term": {"dataset_id": row["dataset_id"]}},
                        {"term": {"fingerprint": sheet["fingerprint"]}},
                    ]
                ),
                size=1,
                source_excludes=["search.summary"],
            )
            hits = found["hits"]["hits"]
            if hits:
                mappings.append(_detail(hits[0]["_source"]))
        return TableView(
            sha256=sha256, file_id=row["id"], filename=row["filename"], dataset_id=row["dataset_id"], mappings=mappings
        )

    @override
    async def list_summaries(self, *, dataset_ids: list[str] | None) -> list[TableMappingSummary]:
        found = await search_page(
            self.client,
            self.index,
            query=bool_query(filters=terms("dataset_id", dataset_ids)),
            sort=[{"is_verified": "asc"}, {"date_updated": "desc"}, {"id": "asc"}],
            limit=10_000,
            source_excludes=["search.files", "mapping", "sample"],
        )
        return [TableMappingSummary.model_validate(source["search"]["summary"]) for source in found.sources]

    @override
    @planned
    async def get(self, mapping_id: str) -> TableMappingRecord | None:
        raise NotImplementedError

    @override
    @planned
    async def save(self, mapping_id: str, *, mapping: TableMapping) -> TableMappingRecord | None:
        raise NotImplementedError

    @override
    @planned
    async def set_verified(self, mapping_id: str, *, user_id: str | None) -> TableMappingRecord | None:
        raise NotImplementedError
