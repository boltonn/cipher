"""Relationship-graph reads the API serves, independent of the backend that stores them.

`PostgresGraphRepository` implements this over `entity_relationship` rows with recursive CTEs;
`Neo4jGraphRepository` runs traversal in Cypher. Writes (`upsert_relationship`,
`delete_relationship`) stay on the Postgres class. See docs/elasticsearch-read-model.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.graph.entity_relationship import (
    GraphResponse,
    PaginatedRelationshipsResponse,
    RelationshipSearchParameters,
    TopConnectionsRequest,
    TopConnectionsResponse,
    TraversalDirection,
)
from cipher.schemas.graph.ontology import RelationshipType


class GraphRepository(ABC):
    """Storage-agnostic operations on the entity relationship graph."""

    @abstractmethod
    async def list_relationships(self, request: RelationshipSearchParameters) -> PaginatedRelationshipsResponse:
        """List confirmed edges, optionally filtered to those touching one entity."""

    @abstractmethod
    async def neighbors(
        self,
        *,
        entity_id: str,
        relationship_types: list[RelationshipType] | None = None,
        direction: TraversalDirection = TraversalDirection.BOTH,
        limit: int = 50,
    ) -> GraphResponse:
        """Return depth-1 neighbours of an entity and the connecting edges."""

    @abstractmethod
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
        include_events: bool = True,
        hide_role_addresses: bool = False,
    ) -> GraphResponse:
        """Return the bounded subgraph reachable from a starting node.

        `min_weight` drops weak weighted edges (e.g. low-count `emailed`)
        while always keeping unweighted typed edges. `roll_up` draws each
        selector with a sole owner as that owner, except the selectors of
        `unrolled_ids` (drawn as their own nodes, joined to the owner by
        `has_selector`); nodes carry `selector_count`; `include_events=False`
        leaves out event participation; `hide_role_addresses` drops
        unowned `noreply@` / `info@` style addresses.
        """

    @abstractmethod
    async def top_connections(self, request: TopConnectionsRequest) -> TopConnectionsResponse:
        """Rank a set of seed nodes' neighbours by summed edge weight, optionally per direction.

        Seeds may be actors (expanded through `has_selector`) or bare selectors, so it
        works before entity resolution; `roll_up` merges neighbour selectors into their
        single owning actor when one exists.
        """
