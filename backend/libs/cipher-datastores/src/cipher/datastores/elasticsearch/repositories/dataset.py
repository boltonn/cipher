"""Datasets on Elasticsearch: the datasets list, a dataset's stats and staging summary.

Each document is the `Dataset` Postgres returns, plus `search`: file count, total size, distinct
filetypes and member count. Stats and staging aggregate `cipher-files` directly.
"""

from collections.abc import Collection
from datetime import UTC, datetime
from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.dataset import DatasetRepository
from cipher.datastores.elasticsearch.indices import DATASETS, FILES
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    get_source,
    term,
    terms,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.registry import planned
from cipher.schemas._base.common import SortOrder
from cipher.schemas.ingestion.dataset import (
    Dataset,
    DatasetCreate,
    DatasetSortField,
    DatasetsRequest,
    DatasetStagingSummary,
    DatasetStatsRequest,
    DatasetStatsResponse,
    DatasetSummary,
    DatasetUpdate,
    FiletypeBreakdownItem,
    FiletypeGroupInventory,
    LoadHistogramBucket,
    PaginatedDatasetsResponse,
)
from elasticsearch import AsyncElasticsearch

_BUCKETS = 65_536


_ROWS = """
SELECT d.*, coalesce(f.file_count, 0) AS file_count, coalesce(f.total_size_bytes, 0) AS total_size_bytes,
       coalesce(f.filetype_count, 0) AS filetype_count,
       (SELECT count(*) FROM user_dataset_access a WHERE a.dataset_id = d.id) AS member_count
FROM dataset d
LEFT JOIN (
    SELECT dataset_id, count(*) AS file_count, coalesce(sum(size), 0) AS total_size_bytes,
           count(DISTINCT filetype) AS filetype_count
    FROM file WHERE dataset_id = ANY(:ids) GROUP BY dataset_id
) f ON f.dataset_id = d.id
WHERE d.id = ANY(:ids)
"""


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = await session.execute(text(_ROWS), {"ids": ids})
    return [
        (
            row["id"],
            document(
                Dataset.model_validate(dict(row)),
                **{k: int(row[k]) for k in ("file_count", "total_size_bytes", "filetype_count", "member_count")},
            ),
        )
        for row in rows.mappings()
    ]


DATASET_PROJECTION = Projection(
    spec=DATASETS,
    repository="dataset",
    build=_build,
    all_ids_sql="SELECT id FROM dataset",
    changed_sql=(
        "SELECT id FROM dataset WHERE date_updated > :since",
        "SELECT DISTINCT dataset_id FROM file WHERE date_updated > :since",
    ),
    tables=frozenset({"dataset", "file", "user_dataset_access"}),
)

_SORT = {
    DatasetSortField.NAME: "name",
    DatasetSortField.DATE_CREATED: "date_created",
    DatasetSortField.DATE_LAST_UPDATED: "date_last_updated",
    DatasetSortField.FILE_COUNT: "search.file_count",
    DatasetSortField.TOTAL_SIZE_BYTES: "search.total_size_bytes",
    DatasetSortField.FILETYPE_COUNT: "search.filetype_count",
}


def _contains(value: str) -> str:
    return "*" + value.replace("\\", "\\\\").replace("*", "\\*").replace("?", "\\?") + "*"


def _range(field_name: str, start: datetime | None, end: datetime | None) -> list[dict]:
    bounds = {k: v.isoformat() for k, v in {"gte": start, "lte": end}.items() if v is not None}
    return [{"range": {field_name: bounds}}] if bounds else []


class ElasticsearchDatasetRepository(DatasetRepository):
    """Dataset reads over `cipher-datasets` and `cipher-files`."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = DATASETS.alias

    @override
    async def get_dataset_by_id(self, dataset_id: str) -> Dataset | None:
        source = await get_source(self.client, self.index, dataset_id)
        return from_source(source, Dataset) if source else None

    @override
    async def get_datasets(
        self, request: DatasetsRequest | dict | None = None, *, accessible_ids: Collection[str] | None = None
    ) -> PaginatedDatasetsResponse:
        request = DatasetsRequest(**request) if isinstance(request, dict) else request or DatasetsRequest()
        accessible = None if accessible_ids is None else set(accessible_ids)
        filters = []
        if accessible is not None:
            filters.append(
                bool_query(
                    should=[*terms("id", sorted(accessible)), {"term": {"is_discoverable": True}}],
                    minimum_should_match=1,
                )
            )
        if request.query:
            pattern = _contains(request.query)
            filters.append(
                bool_query(
                    should=[
                        {"wildcard": {f: {"value": pattern, "case_insensitive": True}}} for f in ("name", "description")
                    ],
                    minimum_should_match=1,
                )
            )
        filters += _range("date_created", request.date_created_from, request.date_created_to)
        filters += _range("date_last_updated", request.date_last_updated_from, request.date_last_updated_to)
        direction = "desc" if request.sort_order == SortOrder.DESC else "asc"
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=filters),
            sort=[{_SORT[DatasetSortField(request.sort_by)]: direction}, {"id": "asc"}],
            from_=(request.page - 1) * request.limit,
            size=request.limit,
            track_total_hits=True,
        )
        total = response["hits"]["total"]["value"]
        data = []
        for hit in response["hits"]["hits"]:
            source = hit["_source"]
            data.append(
                DatasetSummary(
                    **from_source(source, Dataset).model_dump(),
                    **source["search"],
                    has_access=accessible is None or source["id"] in accessible,
                )
            )
        return PaginatedDatasetsResponse(
            total=total,
            page=request.page,
            limit=request.limit,
            data=data,
        )

    @override
    async def get_dataset_stats(self, dataset_id: str, request: DatasetStatsRequest) -> DatasetStatsResponse:
        filters = [{"term": {"dataset_id": dataset_id}}, *term("filetype", request.filetype)]
        filters += [*term("filetype_group", request.filetype_group)]
        filters += _range("search.date_loaded", request.date_from, request.date_to)
        order = [{"_count": "desc"}, {"_key": "asc"}]
        response = await self.client.search(
            index=FILES.alias,
            query=bool_query(filters=filters),
            size=0,
            track_total_hits=True,
            aggs={
                "size": {"sum": {"field": "size"}},
                "types": {
                    "terms": {"field": "filetype", "size": _BUCKETS, "order": order},
                    "aggs": {"group": {"terms": {"field": "filetype_group", "size": 1}}},
                },
                "groups": {"terms": {"field": "filetype_group", "size": _BUCKETS, "order": order}},
                "loaded": {
                    "date_histogram": {
                        "field": "search.date_loaded",
                        "calendar_interval": str(request.granularity),
                        "min_doc_count": 1,
                    }
                },
            },
        )
        aggs = response["aggregations"]
        return DatasetStatsResponse(
            total_files=response["hits"]["total"]["value"],
            total_size_bytes=int(aggs["size"]["value"]),
            by_filetype=[
                FiletypeBreakdownItem(
                    filetype=b["key"], filetype_group=b["group"]["buckets"][0]["key"], count=b["doc_count"]
                )
                for b in aggs["types"]["buckets"]
            ],
            by_filetype_group=[
                FiletypeBreakdownItem(filetype=b["key"], count=b["doc_count"]) for b in aggs["groups"]["buckets"]
            ],
            loaded_over_time=[
                LoadHistogramBucket(date_bucket=datetime.fromtimestamp(b["key"] / 1000, tz=UTC), count=b["doc_count"])
                for b in aggs["loaded"]["buckets"]
            ],
        )

    @override
    async def get_staging_summary(self, dataset_id: str) -> DatasetStagingSummary:
        response = await self.client.search(
            index=FILES.alias,
            query={"term": {"dataset_id": dataset_id}},
            size=0,
            aggs={
                "groups": {
                    "terms": {
                        "field": "filetype_group",
                        "size": _BUCKETS,
                        "missing": "",
                        "order": [{"_count": "desc"}, {"_key": "asc"}],
                    },
                    "aggs": {"size": {"sum": {"field": "size"}}},
                }
            },
        )
        by_group = [
            FiletypeGroupInventory(
                filetype_group=b["key"] or "unknown", count=b["doc_count"], size_bytes=int(b["size"]["value"])
            )
            for b in response["aggregations"]["groups"]["buckets"]
        ]
        dataset = await self.get_dataset_by_id(dataset_id)
        file_count = sum(g.count for g in by_group)
        return DatasetStagingSummary(
            dataset_id=dataset_id,
            is_staged=file_count > 0,
            date_staged=dataset.date_staged if dataset else None,
            file_count=file_count,
            total_size_bytes=sum(g.size_bytes for g in by_group),
            by_group=by_group,
        )

    @override
    @planned
    async def delete_dataset(self, dataset_id: str) -> bool:
        raise NotImplementedError

    @override
    @planned
    async def add_dataset(self, dataset: DatasetCreate) -> Dataset:
        raise NotImplementedError

    @override
    @planned
    async def update_dataset(self, dataset_id: str, data: DatasetUpdate) -> Dataset:
        raise NotImplementedError

    @override
    @planned
    async def get_by_name(self, name: str) -> Dataset | None:
        raise NotImplementedError
