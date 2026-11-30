"""Person reads the API serves, independent of the backend that stores them.

Creating, updating and merging persons stays on the Postgres class. See docs/elasticsearch-read-model.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.identity.person import (
    PaginatedPersonsResponse,
    Person,
    PersonMergeSuggestion,
    PersonSearchParameters,
)


class PersonRepository(ABC):
    """Person lookups, search and merge suggestions."""

    @abstractmethod
    async def get_person_by_id(self, person_id: str) -> Person | None:
        """A person by id."""

    @abstractmethod
    async def search_persons(self, request: PersonSearchParameters) -> PaginatedPersonsResponse:
        """Persons by name or tag text, labels, verification and source, sorted and paginated."""

    @abstractmethod
    async def suggest_merge_candidates(
        self, *, person_id: str, min_similarity: float = 0.5, limit: int = 8
    ) -> list[PersonMergeSuggestion]:
        """Other persons whose representative faces most resemble this person's, most similar first."""
