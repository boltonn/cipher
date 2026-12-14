"""Type-specific detail for an `entity` of type group (1:1 with `entity`), docs/entities.md §4."""

import re

from pydantic import Field

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas.graph.entity import Entity


class GroupKind(StrEnum):
    """What kind of group. An organization is also a group but has its own entity type and table."""

    MAILING_LIST = "mailing_list"
    DISTRIBUTION_LIST = "distribution_list"
    SHARED_MAILBOX = "shared_mailbox"
    CHAT_GROUP = "chat_group"
    BROADCAST_CHANNEL = "broadcast_channel"
    ANALYST_SET = "analyst_set"


_DISTRIBUTION_LIST_RE = re.compile(r"^dl[-_]", re.IGNORECASE)


def is_distribution_list_address(address: str) -> bool:
    """`dl-sales@corp.com`, `DL_Portland@...`: the common Exchange naming for a distribution list."""
    return bool(_DISTRIBUTION_LIST_RE.match(address))


class GroupBase(BaseModel):
    entity_id: str = Field(description="The entity node this detail belongs to")
    dataset_id: str | None = Field(default=None)
    kind: GroupKind
    key: str = Field(
        description="What identifies it in the data: List-Id, list address, chat id; a uuid for analyst sets"
    )
    platform: str | None = Field(default=None, description="email, telegram, slack, whatsapp, ...")
    description: str | None = Field(default=None)


class Group(GroupBase):
    model_config = {"from_attributes": True}


class GroupCreate(BaseModel):
    """An analyst-made group: a saved community, or any set of people picked on the graph."""

    dataset_id: str = Field(description="Dataset this belongs to")
    name: str = Field(min_length=1, max_length=512)
    description: str | None = Field(default=None)
    kind: GroupKind = Field(default=GroupKind.ANALYST_SET)
    member_ids: list[str] = Field(
        default_factory=list, description="Entities to add as members; only people can be members (member_of)"
    )
    evidence: str = Field(default="analyst_set", description="Stored on each member_of edge, e.g. saved_community")


class GroupCreated(BaseModel):
    entity: Entity
    member_count: int = Field(description="People added as members (other entity types are skipped)")
