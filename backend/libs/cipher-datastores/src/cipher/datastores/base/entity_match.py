"""Entity-match reads and writes the API uses (the Verify / Resolve queues), independent of the backend.

See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.graph.entity_match import (
    EntityMatch,
    EntityMatchBatchItem,
    EntityMatchCreate,
    EntityMatchReview,
    EntityMatchSearchParameters,
    PaginatedEntityMatchesResponse,
    PaginatedEntityMatchGroupsResponse,
)
from cipher.schemas.ingestion.enrichment import MergeRuleCount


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

    @abstractmethod
    async def merge_rule_counts(self, *, dataset_id: str) -> list[MergeRuleCount]:
        """Per automatic-merge rule: name groups still merged by it, and those a person unmerged since."""

    @abstractmethod
    async def unresolve_name_group(self, *, entity_id: str, normalized_value: str, reviewed_by: str) -> int:
        """Send a name group resolved to an entity back to the Resolve queue. Returns mentions detached.

        Its mentions lose the entity, the group-level resolution that attached them returns to
        pending, and siblings auto-rejected by that confirmation are reopened. A resolution the
        system made by itself (an automatic merge) is rejected by `reviewed_by` instead, so the
        name is never put back on this entity. Aliases are untouched.
        """

    @abstractmethod
    async def resolve_match(self, match_id: str, review: EntityMatchReview) -> EntityMatch | None:
        """Confirm or reject one candidate. On confirm: attach + merge provisional + reject siblings."""

    @abstractmethod
    async def resolve_matches_batch(self, *, reviewed_by: str, decisions: list[EntityMatchBatchItem]) -> dict[str, int]:
        """Apply many confirm/reject decisions in one transaction (fast bulk annotation)."""

    @abstractmethod
    async def dismiss_name_group(
        self, *, dataset_id: str, normalized_value: str, reviewed_by: str, review_note: str | None = None
    ) -> int:
        """'None of these' -- reject every pending group-level row for a name. Returns rows rejected."""

    @abstractmethod
    async def create_merge_match(self, match: EntityMatchCreate) -> None:
        """Propose merging a provisional entity into a canonical one.

        `match.provisional_entity_id` set; `mention_id` / `normalized_value` null.
        Idempotent on `(dataset_id, provisional_entity_id, entity_id)`; a re-run
        refreshes the score/explanation of a still-`pending` row and never
        touches an analyst decision.
        """
