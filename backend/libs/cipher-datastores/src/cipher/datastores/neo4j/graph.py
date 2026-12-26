"""`GraphRepository` whose traversal edges come from Neo4j; everything else stays on Postgres.

Neo4j is a read model rebuilt from Postgres by `cipher sync-graph`: nodes are
`(:Entity {id})` (plus a label per entity type), relationships use the stored
`relationship_type` name (`EMAILED`, `HAS_SELECTOR`, ...). Nodes and edges carry `dataset_ids`; a scoped
request (`current_scope()`) only walks edges whose relationship and both ends are in a readable dataset,
as Postgres row-level security would. Writes, node details,
event participation and `top_connections` keep using Postgres, so results match the
Postgres adapter edge for edge.
"""

import json
from datetime import datetime
from typing import override

from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.graph import _DEFAULT_MIN_VERIFIED_PHOTOS
from cipher.datastores.postgres.repositories.graph import PostgresGraphRepository
from cipher.datastores.postgres.scope import current_scope
from cipher.datastores.registry import planned
from cipher.schemas.graph.entity_relationship import (
    EntityRelationship,
    EntityRelationshipCreate,
    PaginatedRelationshipEvidence,
    PaginatedRelationshipRows,
    RelationshipEvidenceParameters,
    RelationshipTableSearch,
    RelationshipUpdate,
    TraversalDirection,
)
from cipher.schemas.graph.ontology import RelationshipSource, RelationshipType

_MATCH = {
    TraversalDirection.OUT: "MATCH (a:Entity)-[r]->(b:Entity) WHERE a.id IN $ids",
    TraversalDirection.IN: "MATCH (a:Entity)-[r]->(b:Entity) WHERE b.id IN $ids",
    TraversalDirection.BOTH: """
        CALL () {
            MATCH (a:Entity)-[r]->(b:Entity) WHERE a.id IN $ids RETURN a, r, b
            UNION
            MATCH (a:Entity)-[r]->(b:Entity) WHERE b.id IN $ids RETURN a, r, b
        }
        WITH a, r, b WHERE true""",
}


def _native(value):  # noqa: ANN001, ANN202 -- neo4j temporal or ISO string -> datetime
    if value is None or isinstance(value, datetime):
        return value
    return value.to_native() if hasattr(value, "to_native") else datetime.fromisoformat(value)


def edge_from_record(record) -> EntityRelationship:  # noqa: ANN001
    """A Neo4j `RETURN r, src, dst, rel_type` row as the API's edge model."""
    props = dict(record["r"])
    return EntityRelationship(
        id=props["id"],
        dataset_ids=list(props.get("dataset_ids") or []),
        src_entity_id=record["src"],
        dst_entity_id=record["dst"],
        relationship_type=RelationshipType[record["rel_type"]],
        directed=props.get("directed", True),
        weight=props.get("weight"),
        source=RelationshipSource[props.get("source", "EXTRACTION")],
        attributes=json.loads(props.get("attributes") or "{}"),
        date_observed_start=_native(props.get("date_observed_start")),
        date_observed_end=_native(props.get("date_observed_end")),
        date_created=_native(props["date_created"]),
        date_updated=_native(props["date_updated"]),
    )


class Neo4jGraphRepository(PostgresGraphRepository):
    """Traversal over Neo4j's index-free adjacency; Postgres for the rest."""

    def __init__(self, session: AsyncSession, *, driver, database: str = "neo4j"):  # noqa: ANN001
        super().__init__(session=session)
        self.driver = driver
        self.database = database

    async def _stored_edges(
        self,
        *,
        frontier: set[str],
        relationship_types: list[RelationshipType] | None,
        direction: TraversalDirection,
        limit: int,
        excluded: frozenset[RelationshipType],
        min_weight: float,
    ) -> list[EntityRelationship]:
        scope = current_scope()
        query = f"""
            {_MATCH[direction]}
              AND ($scope IS NULL OR (any(d IN r.dataset_ids WHERE d IN $scope)
                   AND any(d IN a.dataset_ids WHERE d IN $scope) AND any(d IN b.dataset_ids WHERE d IN $scope)))
              AND ($types IS NULL OR type(r) IN $types)
              AND NOT type(r) IN $excluded
              AND ($min_weight <= 0 OR r.weight IS NULL OR r.weight >= $min_weight)
            RETURN r, a.id AS src, b.id AS dst, type(r) AS rel_type
            ORDER BY coalesce(r.weight, 0.0) DESC, r.date_created ASC
            LIMIT $limit
        """
        records, _, _ = await self.driver.execute_query(
            query,
            ids=list(frontier),
            scope=sorted(scope.readable) if scope is not None else None,
            types=[t.name for t in relationship_types] if relationship_types else None,
            excluded=[t.name for t in excluded],
            min_weight=min_weight,
            limit=max(limit, 0),
            database_=self.database,
        )
        return [edge_from_record(record) for record in records]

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
