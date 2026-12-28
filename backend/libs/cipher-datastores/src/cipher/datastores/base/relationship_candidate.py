"""Relationship-candidate reads and writes the API uses (the relationship review queue), independent of the backend.

See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.graph.entity_relationship import (
    PaginatedRelationshipCandidatesResponse,
    RelationshipCandidate,
    RelationshipCandidateSearchParameters,
    RelationshipReview,
)


class RelationshipCandidateRepository(ABC):
    """Proposed edges awaiting review."""

    @abstractmethod
    async def get_by_id(self, candidate_id: str) -> RelationshipCandidate | None:
        """A candidate by id."""

    @abstractmethod
    async def list_candidates(
        self, request: RelationshipCandidateSearchParameters
    ) -> PaginatedRelationshipCandidatesResponse:
        """Candidates by endpoint, dataset and status, by confidence, with both endpoints' names."""

    @abstractmethod
    async def resolve(self, candidate_id: str, review: RelationshipReview) -> RelationshipCandidate | None:
        """Record a decision; on confirm, promote the candidate into `entity_relationship`."""
