"""Locations on Elasticsearch: the map's points, routes and areas, with their shape as a `geo_shape`.

Each document is the `Location` Postgres returns (GeoJSON included), plus `search`: the same shape
indexed for intersection, and whether it is an observed point rather than a gazetteer place.
"""

from typing import override

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.location import LocationRepository
from cipher.datastores.elasticsearch.indices import FILES, IMAGES, LOCATIONS
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    get_source,
    search_page,
    term,
    terms,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.postgres.repositories.location import location_from_row
from cipher.datastores.postgres.tables.location import LocationTable
from cipher.schemas.graph.location import Location, LocationQuery
from cipher.schemas.graph.ontology import LocationSource
from elasticsearch import AsyncElasticsearch

_DATASETS = """
SELECT l.id, array(
    SELECT l.dataset_id WHERE l.dataset_id IS NOT NULL
    UNION SELECT unnest(e.dataset_ids) FROM entity e WHERE e.location_id = l.id
) FROM location l WHERE l.id = ANY(:ids)
"""
"""A place belongs to the dataset it was found in and to every dataset of an entity placed there."""


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = (await session.execute(select(LocationTable).where(LocationTable.id.in_(ids)))).scalars().all()
    datasets = dict((await session.execute(text(_DATASETS), {"ids": ids})).tuples().all())
    docs = []
    for row in rows:
        location = location_from_row(row)
        is_observed = location.geo_json is not None and (
            location.source != LocationSource.NAME_MENTION or location.file_id is not None
        )
        docs.append(
            (
                location.id,
                document(
                    location,
                    shape=location.model_dump(mode="json")["geo_json"],
                    is_observed=is_observed,
                    dataset_ids=sorted(datasets.get(location.id) or []),
                ),
            )
        )
    return docs


LOCATION_PROJECTION = Projection(
    spec=LOCATIONS,
    repository="location",
    build=_build,
    all_ids_sql="SELECT id FROM location",
    dataset_ids_sql="SELECT id FROM location WHERE dataset_id = :dataset_id",
    changed_sql=(
        "SELECT id FROM location WHERE date_updated > :since",
        "SELECT location_id FROM entity WHERE location_id IS NOT NULL AND date_updated > :since",
    ),
    tables=frozenset({"location", "entity"}),
)


def _query(query: LocationQuery) -> dict:
    """The map query: observed locations only, top level unless `parent_id` asks for parts."""
    filters = [{"term": {"search.is_observed": True}}, *terms("dataset_id", query.dataset_ids or None)]
    filters += terms("source", [source.value for source in query.sources] or None)
    filters += terms("category", query.categories or None)
    filters += term("parent_id", query.parent_id)
    must_not = [] if query.parent_id is not None else [{"exists": {"field": "parent_id"}}]
    if query.selectors is not None:
        keys = [
            bool_query(
                filters=[*term("selector_type", s.selector_type.value), *term("selector_value", s.selector_value)]
            )
            for s in query.selectors
        ]
        filters.append(bool_query(should=keys, minimum_should_match=1) if keys else {"match_none": {}})
    if query.bbox is not None:
        west, south, east, north = query.bbox
        box = {"type": "envelope", "coordinates": [[west, north], [east, south]]}
        filters.append({"geo_shape": {"search.shape": {"shape": box, "relation": "intersects"}}})
    if query.date_from is not None or query.date_to is not None:
        bounds = {"gte": query.date_from, "lte": query.date_to}
        filters.append({"range": {"date_recorded": {k: v.isoformat() for k, v in bounds.items() if v is not None}}})
    return bool_query(filters=filters, must_not=must_not)


class ElasticsearchLocationRepository(LocationRepository):
    """Location reads over the `cipher-locations` index (and `cipher-files` / `cipher-images` for image links)."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = LOCATIONS.alias

    @override
    async def get_location(self, location_id: str) -> Location | None:
        source = await get_source(self.client, self.index, location_id)
        return from_source(source, Location) if source else None

    @override
    async def query_locations(self, query: LocationQuery) -> list[Location]:
        found = await search_page(
            self.client,
            self.index,
            query=_query(query),
            sort=(
                [
                    {"sequence": {"order": "asc", "missing": "_last"}},
                    {"date_recorded": {"order": "asc", "missing": "_last"}},
                ]
                if query.parent_id is not None
                else [{"date_recorded": {"order": "desc", "missing": "_last"}}]
            )
            + [{"id": "asc"}],
            page=query.page,
            limit=query.limit,
        )
        return [from_source(source, Location) for source in found.sources]

    @override
    async def count_locations(self, query: LocationQuery) -> int:
        return (await self.client.count(index=self.index, query=_query(query)))["count"]

    @override
    async def get_categories(self) -> list[str]:
        response = await self.client.search(
            index=self.index,
            query={"term": {"search.is_observed": True}},
            size=0,
            aggs={
                "categories": {
                    "terms": {"field": "category", "size": 65_536, "order": [{"_count": "desc"}, {"_key": "asc"}]}
                }
            },
        )
        return [b["key"] for b in response["aggregations"]["categories"]["buckets"]]

    @override
    async def image_ids_for_files(self, file_ids: list[str]) -> dict[str, str]:

        wanted = sorted({file_id for file_id in file_ids if file_id})
        if not wanted:
            return {}
        files = await self.client.mget(index=FILES.alias, ids=wanted, source_includes=["sha256"])
        hashes = {doc["_id"]: doc["_source"]["sha256"] for doc in files["docs"] if doc.get("found")}
        if not hashes:
            return {}
        images = await self.client.mget(index=IMAGES.alias, ids=sorted(set(hashes.values())), source=False)
        found = {doc["_id"] for doc in images["docs"] if doc.get("found")}
        return {file_id: sha256 for file_id, sha256 in hashes.items() if sha256 in found}
