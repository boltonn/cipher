"""Emblems found in images, who they belong to, and their review queue.

Independent of the backend that stores them. See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.identity.emblem import (
    Emblem,
    EmblemAssignmentMethod,
    EmblemCluster,
    EmblemMatch,
    EmblemMatchSearchRequest,
    EmblemSearchRequest,
    EmblemSuggestion,
)

# 0.9 chained unrelated small icons (social buttons, plain shapes) into one group on rag; 0.95 keeps real copies together
LOOK_ALIKE_SIMILARITY = 0.95


class EmblemRepository(ABC):
    """Emblems found in images, who they belong to, and their review queue."""

    @abstractmethod
    async def set_box(self, emblem_id: str, *, box: dict, perceptual_hash: str) -> bool:
        """Redraw an emblem's box. Its embedding is cleared until `find-emblems` embeds the new crop.

        Raises:
            EntityAlreadyExistsError: another emblem in the image already has this box.
        """

    @abstractmethod
    async def add_drawn(self, *, image_id: str, box: dict, perceptual_hash: str) -> str | None:
        """An emblem an analyst boxed, in every dataset (the reader sees) holding the image.

        Returns its id, or None when the reader can see no file with the image.

        Raises:
            EntityAlreadyExistsError: another emblem in the image already has this box.
        """

    @abstractmethod
    async def search(self, request: EmblemSearchRequest) -> tuple[list[Emblem], int]:
        """A page of emblems, most-seen first."""

    @abstractmethod
    async def get(self, emblem_ids: list[str]) -> list[Emblem]:
        """These emblems (those the reader can see)."""

    @abstractmethod
    async def clusters(
        self,
        *,
        datasets: list[str] | None,
        min_similarity: float = LOOK_ALIKE_SIMILARITY,
        max_hash_distance: int = 6,
        max_emblems: int = 5000,
    ) -> list[EmblemCluster]:
        """Unassigned emblems with no owner proposed, grouped into marks that look alike, most-seen first.

        Emblems with a pending proposal are Suggestions; look-alike is by embedding or perceptual hash.
        """

    @abstractmethod
    async def suggestions(
        self,
        *,
        datasets: list[str] | None,
        entity_id: str | None = None,
        min_similarity: float = LOOK_ALIKE_SIMILARITY,
        max_hash_distance: int = 6,
    ) -> list[EmblemSuggestion]:
        """Pending owner proposals, one per look-alike group and owner, best first.

        Args:
            datasets: Only emblems found in these datasets.
            entity_id: Only proposals for this owner (its dossier's suggested emblems).
            min_similarity: Embedding similarity that makes two emblems look alike.
            max_hash_distance: Perceptual-hash distance that makes two emblems look alike.
        """

    @abstractmethod
    async def image_uri(self, image_id: str) -> str | None:
        """Where a file holding the image is stored (one the reader can see)."""

    @abstractmethod
    async def image_dataset_ids(self, image_id: str) -> list[str]:
        """The datasets (the reader sees) holding the image."""

    @abstractmethod
    async def file_uri(self, emblem: Emblem) -> str | None:
        """Where the emblem's image is stored."""

    @abstractmethod
    async def is_owner(self, entity_id: str) -> bool:
        """Whether the entity is an organization or a club group."""

    @abstractmethod
    async def assign(
        self,
        emblem_ids: list[str],
        *,
        entity_id: str,
        method: EmblemAssignmentMethod = EmblemAssignmentMethod.MANUAL,
        confidence: float | None = None,
        user_id: str | None = None,
    ) -> int:
        """Assign emblems to an owner; their pending proposals are settled (this owner confirmed, others rejected).

        An analyst's assignment also makes them reference emblems for matching.
        """

    @abstractmethod
    async def unassign(self, emblem_ids: list[str]) -> int:
        """Take emblems off their owners (back to unidentified)."""

    @abstractmethod
    async def separate(self, emblem_ids: list[str]) -> int:
        """Take these emblems out of their look-alike groups into one group of their own."""

    @abstractmethod
    async def reject_inside(self, emblem_id: str, *, min_overlap: float = 0.8) -> int:
        """Reject the model's unassigned boxes that lie inside an analyst's box: parts of the emblem, not emblems.

        Rejected as the machine's call, so they don't teach `match-emblems` to reject look-alikes.

        Args:
            emblem_id: The analyst's emblem.
            min_overlap: Share of a box's own area inside the analyst's box that makes it a part.
        """

    @abstractmethod
    async def regroup(self, emblem_ids: list[str], *, look_alike_group: str | None) -> int:
        """Put emblems back in a look-alike group (undo of `separate`)."""

    @abstractmethod
    async def reject(
        self,
        emblem_ids: list[str],
        *,
        method: EmblemAssignmentMethod = EmblemAssignmentMethod.MANUAL,
        confidence: float | None = None,
        user_id: str | None = None,
    ) -> int:
        """Not an emblem of interest: unassigned, and its pending proposals rejected."""

    @abstractmethod
    async def unreject(self, emblem_ids: list[str]) -> int:
        """Undo "not an emblem"."""

    @abstractmethod
    async def set_primary(self, emblem_id: str) -> bool:
        """Make an assigned emblem its owner's avatar."""

    @abstractmethod
    async def primary_emblem_ids(self, entity_ids: list[str]) -> dict[str, str]:
        """`{owner id: emblem id}` of each owner's avatar emblem."""

    @abstractmethod
    async def search_matches(self, request: EmblemMatchSearchRequest) -> tuple[list[EmblemMatch], int]:
        """A page of proposals, best first, each with its emblem."""

    @abstractmethod
    async def review(self, match_ids: list[str], *, is_accepted: bool, user_id: str) -> int:
        """Accept (assign the emblem to that owner) or reject proposals."""
