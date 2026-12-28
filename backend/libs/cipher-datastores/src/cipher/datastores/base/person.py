"""Person reads and writes the API uses, independent of the backend that stores them.

See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.datastores.base.entity import Removed
from cipher.schemas.identity.person import (
    PaginatedPersonsResponse,
    Person,
    PersonCreate,
    PersonMergeResult,
    PersonMergeSuggestion,
    PersonSearchParameters,
    PersonUpdate,
)
from cipher.schemas.interaction.tag import TagSource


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

    @abstractmethod
    async def add_person(self, person: PersonCreate, *, source: TagSource | None = None) -> Person:
        """Create a person: its entity and person rows together (same id), keyed for resolution.

        Its `tags` are recorded as `source`'s decision on the entity.
        """

    @abstractmethod
    async def update_person(self, person_id: str, data: PersonUpdate, *, user_id: str) -> Person | None:
        """Update a person by ID; a `tags` list is recorded as `user_id`'s edit on the person's entity."""

    @abstractmethod
    async def delete_person(self, person_id: str) -> Removed:
        """Delete a person (its entity; the person row goes with it).

        Assigned faces are kept, just unlinked. Reviewed `face_match` decisions
        (confirmed / rejected) are kept too -- the person's id still groups the
        faces they were made about; only its pending matches go. A person another
        dataset also holds only leaves the caller's datasets (`delete_or_detach`).
        """

    @abstractmethod
    async def merge_persons(
        self, *, target_id: str, source_id: str, choices: dict[str, object] | None = None
    ) -> PersonMergeResult:
        """An analyst's merge: fold ``source_id`` into ``target_id`` (`fold_entity`).

        An analyst settled the survivor, so it is canonical, not provisional; its `source` (how it was
        first made) is kept.

        Raises:
            ValueError: same id, a missing person, or not both persons.
            MergeConflictError: date of birth or sex differ and `choices` doesn't settle them.
        """
