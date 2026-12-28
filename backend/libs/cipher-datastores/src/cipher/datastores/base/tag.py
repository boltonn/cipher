"""Tag reads and writes the API uses (who labelled what, tag names, tag statistics), independent of the backend.

See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.interaction.tag import (
    TagDefinition,
    TagDefinitionCreate,
    TagDefinitionUpdate,
    TagPublic,
    TagStats,
    TagStepStatus,
    TagTargetType,
)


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

    @abstractmethod
    async def step_status(
        self, *, target_type: TagTargetType, target_id: str, dataset_ids: list[str] | None = None
    ) -> list[TagStepStatus]:
        """For each tag on this content that starts a step: copies waiting for it and copies already done."""

    @abstractmethod
    async def definitions(self, *, target_type: TagTargetType) -> list[TagDefinition]:
        """The vocabulary for a kind of target: every tag in use plus built-ins, with counts; most used first."""

    @abstractmethod
    async def define(self, definition: TagDefinitionCreate, *, user_id: str) -> TagDefinition:
        """Describe a tag: a new one, or one in use that nobody described yet.

        409 (`EntityAlreadyExistsError`) when the name, ignoring case, is built in or already described.
        """

    @abstractmethod
    async def update_definition(self, change: TagDefinitionUpdate) -> None:
        """Set a tag's icon; 404 (`EntityNotFoundError`) for built-in tags (their icons live in code) or unknown names."""
