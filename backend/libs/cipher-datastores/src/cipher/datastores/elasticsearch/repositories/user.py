"""Users on Elasticsearch: who is calling, their memberships, and listings.

Each document is the `User` Postgres returns, plus `search`: memberships and the stored selection.
"""

from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.user import UserRepository
from cipher.datastores.elasticsearch.indices import DATASETS, USERS
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    get_source,
    search_page,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.registry import planned
from cipher.schemas.ingestion.user import PaginatedUsersResponse, User, UserCreate, UsersRequest, UserUpdate
from elasticsearch import AsyncElasticsearch

_ROWS = """
SELECT u.*, coalesce((SELECT array_agg(a.dataset_id ORDER BY a.dataset_id) FROM user_dataset_access a
                      WHERE a.user_id = u.id), '{}') AS dataset_ids
FROM "user" u WHERE u.id = ANY(:ids)
"""


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = await session.execute(text(_ROWS), {"ids": ids})
    return [
        (
            row["id"],
            document(
                User.model_validate(dict(row)),
                dataset_ids=row["dataset_ids"],
                selected_dataset_ids=row["selected_dataset_ids"] or [],
            ),
        )
        for row in rows.mappings()
    ]


USER_PROJECTION = Projection(
    spec=USERS,
    repository="user",
    build=_build,
    all_ids_sql='SELECT id FROM "user"',
    changed_sql=('SELECT id FROM "user" WHERE date_updated > :since',),
    tables=frozenset({"user", "user_dataset_access"}),
)


def _contains(value: str) -> str:
    return "*" + value.replace("\\", "\\\\").replace("*", "\\*").replace("?", "\\?") + "*"


class ElasticsearchUserRepository(UserRepository):
    """User reads over the `cipher-users` index (and `cipher-datasets` for selections)."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = USERS.alias

    @override
    async def get_by_id(self, user_id: str) -> User | None:
        source = await get_source(self.client, self.index, user_id)
        return from_source(source, User) if source else None

    @override
    async def list_users(self, request: UsersRequest) -> PaginatedUsersResponse:
        filters = []
        if request.query:
            pattern = _contains(request.query)
            filters.append(
                bool_query(
                    should=[{"wildcard": {f: {"value": pattern, "case_insensitive": True}}} for f in ("name", "email")],
                    minimum_should_match=1,
                )
            )
        found = await search_page(
            self.client,
            self.index,
            query=bool_query(filters=filters),
            sort=[{"name": "asc"}, {"id": "asc"}],
            page=request.page,
            limit=request.limit,
        )
        return PaginatedUsersResponse(
            total=found.total,
            page=request.page,
            limit=request.limit,
            data=[from_source(source, User) for source in found.sources],
        )

    async def _search_fields(self, user_id: str) -> dict:
        source = await get_source(self.client, self.index, user_id, excludes=["name"])
        return source["search"] if source else {}

    @override
    async def get_dataset_ids(self, user_id: str) -> list[str]:
        return (await self._search_fields(user_id)).get("dataset_ids", [])

    @override
    async def get_dataset_users(self, dataset_id: str) -> list[User]:
        found = await search_page(
            self.client,
            self.index,
            query={"term": {"search.dataset_ids": dataset_id}},
            sort=[{"name": "asc"}, {"id": "asc"}],
            limit=10_000,
        )
        return [from_source(source, User) for source in found.sources]

    @override
    async def get_selected_dataset_ids(self, user: User) -> list[str]:

        fields = await self._search_fields(user.id)
        selected = list(dict.fromkeys(fields.get("selected_dataset_ids", [])))
        if not selected:
            return []
        found = await self.client.mget(index=DATASETS.alias, ids=selected, source=False)
        existing = {doc["_id"] for doc in found["docs"] if doc.get("found")}
        allowed = existing if user.is_admin else existing & set(fields.get("dataset_ids", []))
        return [dataset_id for dataset_id in selected if dataset_id in allowed]

    @override
    @planned
    async def create(self, user: UserCreate) -> User:
        raise NotImplementedError

    @override
    @planned
    async def update(self, user_id: str, data: UserUpdate) -> User | None:
        raise NotImplementedError

    @override
    @planned
    async def delete(self, user_id: str) -> bool:
        raise NotImplementedError

    @override
    @planned
    async def set_selected_dataset_ids(self, user: User, dataset_ids: list[str]) -> list[str]:
        raise NotImplementedError

    @override
    @planned
    async def grant_dataset_access(self, user_id: str, dataset_ids: list[str]) -> None:
        raise NotImplementedError

    @override
    @planned
    async def revoke_dataset_access(self, user_id: str, dataset_ids: list[str]) -> bool:
        raise NotImplementedError

    @override
    @planned
    async def set_dataset_access(self, user_id: str, dataset_ids: list[str]) -> list[str]:
        raise NotImplementedError
