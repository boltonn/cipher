"""Relationships on Elasticsearch: confirmed edges as documents, for lists and lookups by endpoint.

Traversal (`neighbors`, `traverse`, `top_connections`) is deliberately not served here: walking
edges hop by hop is what Postgres recursive CTEs and Neo4j do well and a search index does badly.
Put `graph` on neo4j or postgres for it.
"""

from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.graph import _DEFAULT_MIN_VERIFIED_PHOTOS, GraphRepository
from cipher.datastores.elasticsearch.indices import RELATIONSHIPS
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    search_page,
    term,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.registry import planned, unsupported
from cipher.schemas.graph.entity_relationship import (
    EntityRelationship,
    EntityRelationshipCreate,
    GraphResponse,
    PaginatedRelationshipEvidence,
    PaginatedRelationshipRows,
    PaginatedRelationshipsResponse,
    RelationshipEvidenceParameters,
    RelationshipSearchParameters,
    RelationshipTableSearch,
    RelationshipUpdate,
    TopConnectionsRequest,
    TopConnectionsResponse,
    TraversalDirection,
)
from cipher.schemas.graph.ontology import RelationshipType
from elasticsearch import AsyncElasticsearch

_TRAVERSAL = "graph traversal walks edges hop by hop; put `graph` on neo4j or postgres"


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = (
        await session.execute(text("SELECT * FROM entity_relationship WHERE id = ANY(:ids)"), {"ids": ids})
    ).mappings()
    docs = []
    for row in rows:
        edge = EntityRelationship.model_validate(dict(row))
        docs.append(
            (
                edge.id,
                document(
                    edge, endpoints=[edge.src_entity_id, edge.dst_entity_id], dataset_ids=list(row["dataset_ids"])
                ),
            )
        )
    return docs


RELATIONSHIP_PROJECTION = Projection(
    spec=RELATIONSHIPS,
    repository="graph",
    build=_build,
    all_ids_sql="SELECT id FROM entity_relationship",
    dataset_ids_sql="SELECT id FROM entity_relationship WHERE dataset_ids @> ARRAY[CAST(:dataset_id AS text)]",
    changed_sql=("SELECT id FROM entity_relationship WHERE date_updated > :since",),
    tables=frozenset({"entity_relationship"}),
)


class ElasticsearchGraphRepository(GraphRepository):
    """Relationship reads over the `cipher-relationships` index; traversal is unsupported here."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = RELATIONSHIPS.alias

    @override
    async def list_relationships(self, request: RelationshipSearchParameters) -> PaginatedRelationshipsResponse:
        endpoint = {
            TraversalDirection.OUT: "src_entity_id",
            TraversalDirection.IN: "dst_entity_id",
        }.get(request.direction, "search.endpoints")
        filters = [
            *term("search.dataset_ids", request.dataset_id),
            *term("relationship_type", request.relationship_type),
        ]
        filters += term(endpoint, request.entity_id)
        page = await search_page(
            self.client,
            self.index,
            query=bool_query(filters=filters),
            sort=[{"date_created": "desc"}, {"id": "asc"}],
            page=request.page,
            limit=request.limit,
        )
        return PaginatedRelationshipsResponse(
            total=page.total,
            page=request.page,
            limit=request.limit,
            data=[from_source(source, EntityRelationship) for source in page.sources],
        )

    @override
    @unsupported(reason=_TRAVERSAL)
    async def neighbors(
        self,
        *,
        entity_id: str,
        relationship_types: list[RelationshipType] | None = None,
        direction: TraversalDirection = TraversalDirection.BOTH,
        limit: int = 50,
    ) -> GraphResponse:
        raise NotImplementedError

    @override
    @unsupported(reason=_TRAVERSAL)
    async def traverse(
        self,
        *,
        start_entity_id: str,
        max_depth: int = 2,
        relationship_types: list[RelationshipType] | None = None,
        direction: TraversalDirection = TraversalDirection.BOTH,
        limit: int = 100,
        min_weight: float = 0,
        roll_up: bool = False,
        unrolled_ids: list[str] | None = None,
        hide_role_addresses: bool = False,
    ) -> GraphResponse:
        raise NotImplementedError

    @override
    @unsupported(reason=_TRAVERSAL)
    async def top_connections(self, request: TopConnectionsRequest) -> TopConnectionsResponse:
        raise NotImplementedError

    @override
    @planned
    async def upsert_relationship(
        self, relationship: EntityRelationshipCreate, *, reviewed_by: str | None = None
    ) -> EntityRelationship:
        raise NotImplementedError

    @override
    @planned
    async def delete_relationship(
        self, *, src_entity_id: str, dst_entity_id: str, relationship_type: RelationshipType
    ) -> bool:
        raise NotImplementedError

    @override
    @planned
    async def search_relationship_rows(self, request: RelationshipTableSearch) -> PaginatedRelationshipRows:
        raise NotImplementedError

    @override
    @planned
    async def relationship_evidence(self, request: RelationshipEvidenceParameters) -> PaginatedRelationshipEvidence:
        raise NotImplementedError

    @override
    @planned
    async def update_relationship(
        self, relationship_id: str, update: RelationshipUpdate, *, reviewed_by: str | None
    ) -> EntityRelationship:
        raise NotImplementedError

    @override
    @planned
    async def delete_relationship_by_id(self, relationship_id: str) -> bool:
        raise NotImplementedError

    @override
    @planned
    async def link_header_selectors(self, dataset_id: str, *, entity_ids: list[str] | None = None) -> int:
        raise NotImplementedError

    @override
    @planned
    async def recompute_face_cooccurrence_for_faces(
        self, face_ids: list[str], min_verified_photos: int = _DEFAULT_MIN_VERIFIED_PHOTOS
    ) -> dict[str, int]:
        raise NotImplementedError

    @override
    @planned
    async def recompute_face_cooccurrence_for_images(
        self, image_ids: list[str], min_verified_photos: int = _DEFAULT_MIN_VERIFIED_PHOTOS
    ) -> dict[str, int]:
        raise NotImplementedError
