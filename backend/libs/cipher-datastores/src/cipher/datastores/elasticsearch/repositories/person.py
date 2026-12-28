"""Persons on Elasticsearch: lookups, the person list and merge suggestions.

Each document is the `Person` the Postgres repository returns (entity + person row), plus `search`:
whether it has a name, whether it is auto-created, and how many non-rejected faces it has. Merge suggestions
are the nearest representative faces (`knn`) to each of this person's, in `cipher-faces`.
"""

import re
from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.entity import Removed
from cipher.datastores.base.person import PersonRepository
from cipher.datastores.elasticsearch.indices import FACES, PERSONS
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    get_source,
    inner_product,
    knn_query,
    mget_sources,
    search_page,
    term,
    terms,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.registry import planned
from cipher.schemas._base.common import SortOrder
from cipher.schemas.identity.person import (
    PaginatedPersonsResponse,
    Person,
    PersonCreate,
    PersonMergeResult,
    PersonMergeSuggestion,
    PersonSearchParameters,
    PersonSortField,
    PersonUpdate,
)
from cipher.schemas.interaction.tag import TagSource
from elasticsearch import AsyncElasticsearch

_ROWS = """
SELECT e.id, e.dataset_ids, e.display_name AS name, e.aliases, e.notes, e.tags,
       p.date_of_birth, p.sex, p.place_of_birth, p.nationalities, e.is_verified, e.is_provisional,
       CASE WHEN e.source = 'FACE_CLUSTERING' THEN 'face_clustering' ELSE 'manual' END AS source,
       e.date_created, greatest(e.date_updated, p.date_updated) AS date_updated,
       (SELECT count(*) FROM face f WHERE f.person_id = p.id AND f.date_rejected IS NULL) AS face_count
FROM entity e JOIN person p ON p.id = e.id WHERE e.id = ANY(:ids)
"""


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    docs = []
    for row in (await session.execute(text(_ROWS), {"ids": ids})).mappings():
        person = Person.model_validate(dict(row))
        docs.append(
            (
                person.id,
                document(
                    person,
                    is_named=bool(person.name),
                    is_provisional=row["is_provisional"],
                    face_count=row["face_count"],
                    dataset_ids=list(row["dataset_ids"]),
                ),
            )
        )
    return docs


PERSON_PROJECTION = Projection(
    spec=PERSONS,
    repository="person",
    build=_build,
    all_ids_sql="SELECT id FROM person",
    changed_sql=(
        "SELECT id FROM person WHERE date_updated > :since",
        "SELECT id FROM entity WHERE entity_type = 'PERSON' AND date_updated > :since",
        "SELECT DISTINCT person_id FROM face WHERE date_updated > :since",
    ),
    tables=frozenset({"person", "entity", "face"}),
)


def _contains(value: str) -> str:
    return "*" + re.sub(r"([\\*?])", r"\\\1", value) + "*"


class ElasticsearchPersonRepository(PersonRepository):
    """Person reads over the `cipher-persons` index."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = PERSONS.alias

    @override
    async def get_person_by_id(self, person_id: str) -> Person | None:
        source = await get_source(self.client, self.index, person_id)
        return from_source(source, Person) if source else None

    @override
    async def search_persons(self, request: PersonSearchParameters) -> PaginatedPersonsResponse:
        filters = [*terms("tags", request.tags), *term("is_verified", request.is_verified)]
        if not request.include_provisional:
            filters.append({"term": {"search.is_provisional": False}})
        filters += term("source", request.source)
        if request.query:
            pattern = _contains(request.query)
            filters.append(
                bool_query(
                    should=[
                        {"wildcard": {name: {"value": pattern, "case_insensitive": True}}} for name in ("name", "tags")
                    ],
                    minimum_should_match=1,
                )
            )
        if request.unnamed is True:
            filters.append({"term": {"search.is_named": False}})
        elif request.unnamed is False:
            filters.append({"exists": {"field": "name"}})
        if request.sort_by == PersonSortField.RELEVANCE:
            sort = [
                {"is_verified": "desc"},
                {"search.is_named": "desc"},
                {"search.face_count": "desc"},
                {"name": {"order": "asc", "missing": "_last"}},
            ]
        else:
            column = {
                PersonSortField.NAME: "name",
                PersonSortField.DATE_CREATED: "date_created",
                PersonSortField.DATE_UPDATED: "date_updated",
            }[request.sort_by]
            direction = "desc" if request.sort_order == SortOrder.DESC else "asc"
            sort = [{"search.is_named": "desc"}, {column: {"order": direction, "missing": "_last"}}]
        found = await search_page(
            self.client,
            self.index,
            query=bool_query(filters=filters),
            sort=[*sort, {"id": "asc"}],
            page=request.page,
            limit=request.limit,
        )
        return PaginatedPersonsResponse(
            total=found.total,
            page=request.page,
            limit=request.limit,
            data=[from_source(source, Person) for source in found.sources],
        )

    @override
    async def suggest_merge_candidates(
        self, *, person_id: str, min_similarity: float = 0.5, limit: int = 8
    ) -> list[PersonMergeSuggestion]:
        representative = [{"term": {"is_representative": True}}, {"exists": {"field": "search.embedding"}}]
        mine = await self.client.search(
            index=FACES.alias,
            query=bool_query(filters=[{"term": {"person_id": person_id}}, *representative]),
            size=10_000,
            source_includes=["search.embedding"],
        )
        vectors = [hit["_source"]["search"]["embedding"] for hit in mine["hits"]["hits"]]
        if not vectors:
            return []
        response = await self.client.search(
            index=FACES.alias,
            query={
                "dis_max": {
                    "queries": [
                        knn_query(
                            embedding=vector,
                            filters=[
                                *representative,
                                {"exists": {"field": "person_id"}},
                                bool_query(must_not=[{"term": {"person_id": person_id}}]),
                            ],
                            min_similarity=min_similarity,
                            wanted=limit,
                        )
                        for vector in vectors
                    ]
                }
            },
            size=0,
            aggs={
                "people": {
                    "terms": {"field": "person_id", "size": limit, "order": [{"best": "desc"}, {"_key": "asc"}]},
                    "aggs": {"best": {"max": {"script": "_score"}}},
                }
            },
        )
        buckets = response["aggregations"]["people"]["buckets"]
        persons = await mget_sources(self.client, self.index, [bucket["key"] for bucket in buckets])
        return [
            PersonMergeSuggestion(
                **from_source(persons[bucket["key"]], Person).model_dump(),
                similarity_score=inner_product(bucket["best"]["value"]),
            )
            for bucket in buckets
            if bucket["key"] in persons
        ]

    @override
    @planned
    async def add_person(self, person: PersonCreate, *, source: TagSource | None = None) -> Person:
        raise NotImplementedError

    @override
    @planned
    async def update_person(self, person_id: str, data: PersonUpdate, *, user_id: str) -> Person | None:
        raise NotImplementedError

    @override
    @planned
    async def delete_person(self, person_id: str) -> Removed:
        raise NotImplementedError

    @override
    @planned
    async def merge_persons(
        self, *, target_id: str, source_id: str, choices: dict[str, object] | None = None
    ) -> PersonMergeResult:
        raise NotImplementedError
