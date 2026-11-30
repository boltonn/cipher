"""Dataset profiles on Elasticsearch: the stored per-dataset profile rows, merged as Postgres merges them."""

from typing import override

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.dataset_profile import DatasetProfileRepository, merge_profiles
from cipher.datastores.elasticsearch.read_model import NOT_INDEXED, IndexSpec, bool_query, terms
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.postgres.tables.dataset_profile import DatasetProfileTable
from cipher.schemas.ingestion.dataset_profile import DatasetProfile
from elasticsearch import AsyncElasticsearch

DATASET_PROFILES = IndexSpec(name="dataset-profiles", properties={"search": {"properties": {"profile": NOT_INDEXED}}})


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = (await session.execute(select(DatasetProfileTable).where(DatasetProfileTable.dataset_id.in_(ids)))).scalars()
    docs = []
    for row in rows:
        profile = {c.name: getattr(row, c.name) for c in row.__table__.columns}
        profile["date_computed"] = profile["date_computed"].isoformat() if profile["date_computed"] else None
        profile.pop("brief", None)
        docs.append((row.dataset_id, {"dataset_id": row.dataset_id, "search": {"profile": profile}}))
    return docs


DATASET_PROFILE_PROJECTION = Projection(
    spec=DATASET_PROFILES,
    repository="dataset_profile",
    build=_build,
    all_ids_sql="SELECT dataset_id FROM dataset_profile",
    changed_sql=("SELECT dataset_id FROM dataset_profile WHERE date_computed > :since",),
    tables=frozenset({"dataset_profile"}),
)


class ElasticsearchDatasetProfileRepository(DatasetProfileRepository):
    """Dataset-profile reads over `cipher-dataset-profiles` (and `cipher-datasets` for which exist)."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = DATASET_PROFILES.alias

    @override
    async def get_merged(self, *, dataset_ids: list[str] | None) -> DatasetProfile:
        from cipher.datastores.elasticsearch.repositories.dataset import DATASETS

        existing = await self.client.search(
            index=DATASETS.alias,
            query=bool_query(filters=terms("id", dataset_ids)),
            size=10_000,
            source=False,
        )
        ids = [hit["_id"] for hit in existing["hits"]["hits"]]
        found = await self.client.mget(index=self.index, ids=ids or ["-"]) if ids else {"docs": []}
        profiles = [doc["_source"]["search"]["profile"] for doc in found["docs"] if doc.get("found")]
        return merge_profiles(profiles=profiles, dataset_ids=ids)
