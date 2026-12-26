"""Search records on Elasticsearch: a stored search, its trail and a user's history.

Each document is the `SearchRecord` Postgres returns, plus the cached AI reading under `search`.
"""

from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.search_record import SearchRecordRepository
from cipher.datastores.elasticsearch.indices import SEARCH_RECORDS
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    search_page,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.registry import planned
from cipher.schemas.interaction.search_record import PaginatedSearchHistory, SearchRecord, SearchRequest
from elasticsearch import AsyncElasticsearch, NotFoundError


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = await session.execute(text("SELECT * FROM search WHERE id = ANY(:ids)"), {"ids": ids})
    return [
        (row["id"], document(SearchRecord.model_validate(dict(row)), llm_plan=row["llm_plan"]))
        for row in rows.mappings()
    ]


SEARCH_RECORD_PROJECTION = Projection(
    spec=SEARCH_RECORDS,
    repository="search_record",
    build=_build,
    all_ids_sql="SELECT id FROM search",
    changed_sql=("SELECT id FROM search WHERE date_updated > :since",),
    tables=frozenset({"search"}),
)


class ElasticsearchSearchRecordRepository(SearchRecordRepository):
    """Search-record reads over the `cipher-search-records` index."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = SEARCH_RECORDS.alias

    async def _source(self, search_id: str) -> dict | None:
        try:
            return (await self.client.get(index=self.index, id=search_id))["_source"]
        except NotFoundError:
            return None

    @override
    async def get(self, search_id: str) -> SearchRecord | None:
        source = await self._source(search_id)
        return from_source(source, SearchRecord) if source else None

    @override
    async def trail(self, search_id: str, *, max_steps: int = 20) -> list[SearchRecord]:
        chain: list[SearchRecord] = []
        record = await self.get(search_id)
        while record is not None:
            chain.append(record)
            if len(chain) > max_steps or record.parent_id is None:
                break
            parent = await self.get(record.parent_id)
            record = parent if parent is not None and parent.user_id == record.user_id else None
        return list(reversed(chain))

    @override
    async def get_ai(self, search_id: str) -> dict | None:
        source = await self._source(search_id)
        return source["search"].get("llm_plan") if source else None

    @override
    async def history(
        self, *, user_id: str, saved: bool | None = None, page: int = 1, limit: int = 20
    ) -> PaginatedSearchHistory:
        filters = [{"term": {"user_id": user_id}}]
        if saved is not None:
            exists = {"exists": {"field": "date_saved"}}
            filters.append(exists if saved else bool_query(must_not=[exists]))
        found = await search_page(
            self.client,
            self.index,
            query=bool_query(filters=filters),
            sort=[{"date_last_run": "desc"}, {"id": "asc"}],
            page=page,
            limit=limit,
        )
        return PaginatedSearchHistory(
            total=found.total,
            page=page,
            limit=limit,
            data=[from_source(source, SearchRecord) for source in found.sources],
        )

    @override
    @planned
    async def record(self, *, user_id: str, request: SearchRequest) -> SearchRecord:
        raise NotImplementedError

    @override
    @planned
    async def save_ai(self, search_id: str, reading: dict) -> None:
        raise NotImplementedError

    @override
    @planned
    async def set_saved(self, search_id: str, *, saved: bool, name: str | None = None) -> SearchRecord:
        raise NotImplementedError
