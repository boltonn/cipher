"""Tag reads the API serves (who labelled what, tag names, tag statistics), independent of the backend.

Labelling and scoring stay on the Postgres class, the one write path for tags. See
docs/elasticsearch-read-model.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.interaction.tag import TagPublic, TagStats, TagTargetType


class TagRepository(ABC):
    """Every source's tag decisions on targets."""

    @abstractmethod
    async def list_for_target(self, *, target_type: TagTargetType, target_id: str) -> list[TagPublic]:
        """Every source's decision on a target, newest first, with users' display names."""

    @abstractmethod
    async def label_authors(
        self, *, target_type: TagTargetType, target_ids: list[str], tag: str, exclude_user_id: str
    ) -> list[str]:
        """Names of the other users holding a label for `tag` on these targets."""

    @abstractmethod
    async def names(self, *, target_type: TagTargetType, query: str | None = None, limit: int = 50) -> list[str]:
        """Tag names in use on this kind of target, most used first, optionally containing `query`."""

    @abstractmethod
    async def stats(self, *, user_id: str, limit: int = 200) -> list[TagStats]:
        """Per tag and target kind: analyst positives and negatives, model coverage, `user_id`'s labels."""
