"""Relationship-candidate reads the API serves (the relationship review queue), independent of the backend.

Proposing and resolving candidates stays on the Postgres class. See docs/elasticsearch-read-model.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.graph.entity_relationship import (
    PaginatedRelationshipCandidatesResponse,
    RelationshipCandidate,
    RelationshipCandidateSearchParameters,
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
