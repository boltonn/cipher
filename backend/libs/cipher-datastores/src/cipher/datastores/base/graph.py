"""Relationship-graph reads and writes the API uses, independent of the backend that stores them.

`PostgresGraphRepository` implements this over `entity_relationship` rows with recursive CTEs;
`Neo4jGraphRepository` runs traversal in Cypher. See docs/datastores.md.
"""

from abc import ABC, abstractmethod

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

# A pair of already-identified people sharing a single photo is a weak signal;
# an `appears_in_photo_with` edge between two verified faces is only kept once
# they share at least this many photos. Edges backed by a *pending* face match
# (a lead) are kept regardless of count. Set to 1 to keep every co-occurrence.
_DEFAULT_MIN_VERIFIED_PHOTOS = 2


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
        hide_role_addresses: bool = False,
    ) -> GraphResponse:
        """Return the bounded subgraph reachable from a starting node.

        `min_weight` drops weak weighted edges (e.g. low-count `emailed`)
        while always keeping unweighted typed edges. `roll_up` draws each
        selector with a sole owner as that owner, except the selectors of
        `unrolled_ids` (drawn as their own nodes, joined to the owner by
        `has_selector`); nodes carry `selector_count`; `hide_role_addresses` drops
        unowned `noreply@` / `info@` style addresses.
        """

    @abstractmethod
    async def top_connections(self, request: TopConnectionsRequest) -> TopConnectionsResponse:
        """Rank a set of seed nodes' neighbours by summed edge weight, optionally per direction.

        Seeds may be actors (expanded through `has_selector`) or bare selectors, so it
        works before entity resolution; `roll_up` merges neighbour selectors into their
        single owning actor when one exists.
        """

    @abstractmethod
    async def upsert_relationship(
        self, relationship: EntityRelationshipCreate, *, reviewed_by: str | None = None
    ) -> EntityRelationship:
        """Create or update a confirmed edge, keyed by (src, dst, relationship_type).

        `reviewed_by` is the analyst adding it (from the session); a pipeline passes none, and then
        never changes an edge an analyst made or edited (`manual`).
        """

    @abstractmethod
    async def delete_relationship(
        self, *, src_entity_id: str, dst_entity_id: str, relationship_type: RelationshipType
    ) -> bool:
        """Delete a confirmed edge identified by its (src, dst, type) triple (`delete_or_detach` when shared)."""

    @abstractmethod
    async def search_relationship_rows(self, request: RelationshipTableSearch) -> PaginatedRelationshipRows:
        """Stored relationships with both ends named: dataset-wide, or touching some entities."""

    @abstractmethod
    async def relationship_evidence(self, request: RelationshipEvidenceParameters) -> PaginatedRelationshipEvidence:
        """The files, photos and decisions behind one relationship (see `relationship_evidence`)."""

    @abstractmethod
    async def update_relationship(
        self, relationship_id: str, update: RelationshipUpdate, *, reviewed_by: str | None
    ) -> EntityRelationship:
        """Change a stored relationship; it becomes the analyst's (`manual`).

        Type and weight change when given; dates and phone kind change when sent, null clearing them.

        Raises:
            EntityAlreadyExistsError: these two already have a relationship of the new type.
        """

    @abstractmethod
    async def delete_relationship_by_id(self, relationship_id: str) -> bool:
        """Delete one stored relationship (`delete_or_detach` when shared). Returns whether it existed."""

    @abstractmethod
    async def link_header_selectors(self, dataset_id: str, *, entity_ids: list[str] | None = None) -> int:
        """Reconcile inferred `has_selector` edges between actors and the selectors they appear with.

        Contact-card names are linked to every selector in the same record. Email
        header addresses are linked only on evidence of ownership (the address spells
        the actor's name, or the actor's name dominates its header slots -- see
        `selector_links`). Inferred edges that no longer qualify are removed; manual
        and other-source edges are never touched, and an address an analyst has
        linked by hand is left exactly as they set it. Called by the `resolve-entities`
        sweep and after a Review-queue name resolution, which passes `entity_ids` (the entities
        it just resolved names to) so only the addresses they appear with are replanned. Returns
        the number of pairs linked.
        """

    @abstractmethod
    async def recompute_face_cooccurrence_for_faces(
        self, face_ids: list[str], min_verified_photos: int = _DEFAULT_MIN_VERIFIED_PHOTOS
    ) -> dict[str, int]:
        """Recompute `appears_in_photo_with` edges for the images these faces sit in.

        Convenience wrapper over `recompute_face_cooccurrence_for_images` that
        resolves the faces to their images first -- so it must run *before* the
        faces are deleted. For a post-deletion refresh, capture the image ids
        up front and call the image variant.
        """

    @abstractmethod
    async def recompute_face_cooccurrence_for_images(
        self, image_ids: list[str], min_verified_photos: int = _DEFAULT_MIN_VERIFIED_PHOTOS
    ) -> dict[str, int]:
        """Re-derive `appears_in_photo_with` edges for a set of images.

        Same reconciliation as `rebuild_face_cooccurrence`, scoped to the given
        images: each affected edge keeps its evidence from other images and only
        has these images' contribution rewritten, so confirming or rejecting one
        match immediately adds or prunes the right photo -- and deletes the edge
        once nothing supports it or it drops back below the noise floor. Safe to
        call inline after a face assignment, a match review, or a face deletion.
        """
