"""Relationship candidates on Elasticsearch: the relationship review queue.

Each document is the `RelationshipCandidate` Postgres returns; endpoint names are read from
`cipher-entities` at query time, as Postgres joins them.
"""

from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.relationship_candidate import RelationshipCandidateRepository
from cipher.datastores.elasticsearch.read_model import (
    KEYWORD,
    NOT_INDEXED,
    IndexSpec,
    bool_query,
    document,
    from_source,
    get_source,
    mget_sources,
    search_page,
    term,
)
from cipher.datastores.elasticsearch.repositories.entity import ENTITIES
from cipher.datastores.elasticsearch.sync import Projection
from cipher.schemas.graph.entity_relationship import (
    PaginatedRelationshipCandidatesResponse,
    RelationshipCandidate,
    RelationshipCandidateSearchParameters,
)
from elasticsearch import AsyncElasticsearch

RELATIONSHIP_CANDIDATES = IndexSpec(
    name="relationship-candidates",
    properties={
        "confidence": {"type": "double"},
        "attributes": NOT_INDEXED,
        "search": {"properties": {"endpoints": KEYWORD}},
    },
)


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = (
        await session.execute(text("SELECT * FROM entity_relationship_candidate WHERE id = ANY(:ids)"), {"ids": ids})
    ).mappings()
    docs = []
    for row in rows:
        candidate = RelationshipCandidate.model_validate(dict(row))
        docs.append((candidate.id, document(candidate, endpoints=[candidate.src_entity_id, candidate.dst_entity_id])))
    return docs


RELATIONSHIP_CANDIDATE_PROJECTION = Projection(
    spec=RELATIONSHIP_CANDIDATES,
    repository="relationship_candidate",
    build=_build,
    all_ids_sql="SELECT id FROM entity_relationship_candidate",
    dataset_ids_sql="SELECT id FROM entity_relationship_candidate WHERE dataset_id = :dataset_id",
    changed_sql=("SELECT id FROM entity_relationship_candidate WHERE date_updated > :since",),
    tables=frozenset({"entity_relationship_candidate"}),
)


class ElasticsearchRelationshipCandidateRepository(RelationshipCandidateRepository):
    """Relationship-candidate reads over the `cipher-relationship-candidates` index."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = RELATIONSHIP_CANDIDATES.alias

    @override
    async def get_by_id(self, candidate_id: str) -> RelationshipCandidate | None:
        source = await get_source(self.client, self.index, candidate_id)
        return from_source(source, RelationshipCandidate) if source else None

    @override
    async def list_candidates(
        self, request: RelationshipCandidateSearchParameters
    ) -> PaginatedRelationshipCandidatesResponse:
        filters = [*term("src_entity_id", request.src_entity_id), *term("dst_entity_id", request.dst_entity_id)]
        filters += [*term("search.endpoints", request.entity_id), *term("dataset_id", request.dataset_id)]
        filters += term("status", request.status)
        found = await search_page(
            self.client,
            self.index,
            query=bool_query(filters=filters),
            sort=[{"confidence": request.sort_order.value}, {"id": "asc"}],
            page=request.page,
            limit=request.limit,
        )
        candidates = [from_source(source, RelationshipCandidate) for source in found.sources]
        names = await mget_sources(
            self.client, ENTITIES.alias, [c.src_entity_id for c in candidates] + [c.dst_entity_id for c in candidates]
        )

        def name(entity_id: str) -> str | None:
            return names[entity_id]["display_name"] if entity_id in names else None

        return PaginatedRelationshipCandidatesResponse(
            total=found.total,
            page=request.page,
            limit=request.limit,
            data=[
                c.model_copy(update={"src_name": name(c.src_entity_id), "dst_name": name(c.dst_entity_id)})
                for c in candidates
            ],
        )
