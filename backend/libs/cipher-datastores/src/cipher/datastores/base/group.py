"""Groups (chats, clubs, crews) and who may join them.

Independent of the backend that stores them. See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.graph.entity import Entity
from cipher.schemas.graph.group import GroupCreate
from cipher.schemas.graph.ontology import RelationshipType


class GroupRepository(ABC):
    """Groups (chats, clubs, crews) and who may join them."""

    @abstractmethod
    async def check_member(self, *, relationship_type: RelationshipType, member: Entity, group: Entity) -> None:
        """Refuse a `member_of` edge into a group whose kind doesn't take this member (a phone in a club).

        Raises:
            ValueError: naming who the group's kind takes.
        """

    @abstractmethod
    async def create_group(
        self,
        request: GroupCreate,
        *,
        reviewed_by: str | None,
        key: str | None = None,
        platform: str | None = None,
        selector_id: str | None = None,
    ) -> tuple[Entity, int]:
        """Create the group, link its own selector, and add the members its kind takes.

        Args:
            request: The kind's create model; its `member_types` decide which of `member_ids` join.
            reviewed_by: The analyst saving it, recorded on every edge.
            key: What identifies it in the data (its address, chat id); a uuid when None.
            platform: email, telegram, ...
            selector_id: The group's own address or handle, linked by `has_selector`.

        Returns:
            The entity and how many members were added.

        Raises:
            EntityAlreadyExistsError: a group of this kind with this key already exists.
        """
