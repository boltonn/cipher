"""Entity-match reads the API serves (the Verify / Resolve queues), independent of the backend.

Writes (resolve, reopen, dismiss, merge proposals) stay on the Postgres class. See
docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.graph.entity_match import (
    EntityMatch,
    EntityMatchSearchParameters,
    PaginatedEntityMatchesResponse,
    PaginatedEntityMatchGroupsResponse,
)


class EntityMatchRepository(ABC):
    """Proposed resolutions and merges awaiting review."""

    @abstractmethod
    async def list_matches(self, request: EntityMatchSearchParameters) -> PaginatedEntityMatchesResponse:
        """Filtered, sorted, paginated matches."""

    @abstractmethod
    async def list_match_groups(self, request: EntityMatchSearchParameters) -> PaginatedEntityMatchGroupsResponse:
        """The Resolve queue: one row per name group with its best candidate and the alternatives."""

    @abstractmethod
    async def list_for_provisional(self, *, provisional_entity_id: str) -> list[EntityMatch]:
        """Merge proposals for one provisional entity, best first."""

    @abstractmethod
    async def list_duplicates_of(self, *, entity_id: str) -> list[EntityMatch]:
        """Pending proposals that an auto-created entity or an unresolved name group is this entity, best first."""

    @abstractmethod
    async def list_for_name_group(self, *, dataset_id: str, normalized_value: str) -> list[EntityMatch]:
        """Every group-level candidate for one name group, best first."""

    @abstractmethod
    async def pending_resolutions(self, *, dataset_id: str, names: list[str]) -> dict[str, list[EntityMatch]]:
        """Pending name-group resolutions for these names, best first, with the candidate entity's name."""
