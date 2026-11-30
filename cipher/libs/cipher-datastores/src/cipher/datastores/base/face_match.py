"""Face-match reads the API serves (the face review queue), independent of the backend that stores them.

Creating and resolving matches stays on the Postgres class. See docs/elasticsearch-read-model.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.identity.face_match import FaceMatch, FaceMatchSearchParameters, PaginatedFaceMatchesResponse


class FaceMatchRepository(ABC):
    """Candidate face-to-person matches."""

    @abstractmethod
    async def get_match_by_id(self, match_id: str) -> FaceMatch | None:
        """A match by id."""

    @abstractmethod
    async def list_matches(self, request: FaceMatchSearchParameters) -> PaginatedFaceMatchesResponse:
        """Matches by face, person, status and similarity, sorted and paginated."""
