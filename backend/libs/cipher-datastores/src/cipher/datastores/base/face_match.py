"""Face-match reads and writes the API uses (the face review queue), independent of the backend that stores them.

See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.identity.face_match import (
    FaceMatch,
    FaceMatchCreate,
    FaceMatchReview,
    FaceMatchSearchParameters,
    PaginatedFaceMatchesResponse,
)


class FaceMatchRepository(ABC):
    """Candidate face-to-person matches."""

    @abstractmethod
    async def get_match_by_id(self, match_id: str) -> FaceMatch | None:
        """A match by id."""

    @abstractmethod
    async def list_matches(self, request: FaceMatchSearchParameters) -> PaginatedFaceMatchesResponse:
        """Matches by face, person, status and similarity, sorted and paginated."""

    @abstractmethod
    async def create_matches_batch(self, matches: list[FaceMatchCreate]) -> None:
        """Bulk propose candidate matches, e.g. from a matching job."""

    @abstractmethod
    async def resolve_match(self, match_id: str, review: FaceMatchReview) -> FaceMatch | None:
        """Record an analyst's decision on a candidate match.

        Confirming a match assigns the face to the person and rejects any
        other pending candidates proposed for that same face, since a face
        can only belong to one person.
        """
