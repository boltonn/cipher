"""Global-search name lookups on Elasticsearch, over `cipher-files` and `cipher-locations`.

No index of its own. Totals stop counting past the cap (`track_total_hits`), as Postgres stops its count.
"""

from typing import override

from cipher.datastores.base.global_search import COUNT_CAP, GlobalSearchRepository
from cipher.datastores.elasticsearch.indices import FILES, LOCATIONS
from cipher.datastores.elasticsearch.read_model import bool_query, from_source, terms
from cipher.schemas._base.base import BaseModel
from cipher.schemas.graph.location import Location
from cipher.schemas.ingestion.file import File
from cipher.schemas.interaction.global_search import Lane
from elasticsearch import AsyncElasticsearch


def _like(field_name: str, query: str) -> dict:
    pattern = "*" + query.replace("\\", "\\\\").replace("*", "\\*").replace("?", "\\?") + "*"
    return {"wildcard": {field_name: {"value": pattern, "case_insensitive": True}}}


class ElasticsearchGlobalSearchRepository(GlobalSearchRepository):
    """Name lookups over the file and location indices."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client

    async def _lane[M: BaseModel](
        self, index: str, *, filters: list[dict], sort: list, limit: int, cap: int, model: type[M], offset: int = 0
    ) -> Lane[M]:
        response = await self.client.search(
            index=index,
            query=bool_query(filters=filters),
            sort=sort,
            size=limit,
            from_=offset,
            track_total_hits=cap + 1,
            source_excludes=["search"],
        )
        total = response["hits"]["total"]
        exact = total["relation"] == "eq" and total["value"] <= cap
        return Lane(
            items=[from_source(hit["_source"], model) for hit in response["hits"]["hits"]],
            total=min(total["value"], cap),
            total_is_exact=exact,
        )

    @override
    async def files_by_name(
        self,
        *,
        query: str,
        dataset_ids: list[str] | None,
        filetype_groups: list[str] | None = None,
        limit: int = 5,
        offset: int = 0,
        cap: int = COUNT_CAP,
    ) -> Lane[File]:
        filters = [_like("filename", query), *terms("dataset_id", dataset_ids)]
        filters += terms("filetype_group", filetype_groups or None)
        sort = [{"date_created": {"order": "desc", "missing": "_last"}}, {"id": "asc"}]
        return await self._lane(
            FILES.alias, filters=filters, sort=sort, limit=limit, offset=offset, cap=cap, model=File
        )

    @override
    async def places_by_name(
        self, *, query: str, limit: int = 3, offset: int = 0, cap: int = COUNT_CAP
    ) -> Lane[Location]:
        sort = [{"name": "asc"}, {"id": "asc"}]
        return await self._lane(
            LOCATIONS.alias,
            filters=[_like("name", query)],
            sort=sort,
            limit=limit,
            offset=offset,
            cap=cap,
            model=Location,
        )
