"""Groups: one model per kind, saying what the group is, what it needs and who can join, docs/entities.md §4.

A group is people who belong together without being a formal organization. Each kind's model is the
documentation (docstring + field descriptions, served on the ontology page) and the check: creating a
group validates against its kind's model, and a ``member_of`` edge into a group must pass ``check_member``.
"""

import re
from typing import Annotated, Any, ClassVar

from pydantic import Discriminator, Field, Tag

from cipher.schemas._base.base import BaseModel
from cipher.schemas.graph.entity import Entity
from cipher.schemas.graph.ontology import (
    EntityType,
    GroupKind,
    GroupRole,
    OntologyGroupField,
    OntologyGroupKind,
    SelectorType,
)

DISTRIBUTION_LIST_PATTERN = r"^dl[-_]"
"""A `dl-`/`dl_` address prefix (case-insensitive): Exchange's naming for a distribution list."""
_DISTRIBUTION_LIST_RE = re.compile(DISTRIBUTION_LIST_PATTERN, re.IGNORECASE)


def is_distribution_list_address(address: str) -> bool:
    """`dl-sales@corp.com`, `DL_Portland@...`: the common Exchange naming for a distribution list."""
    return bool(_DISTRIBUTION_LIST_RE.match(address))


class MemberTypes(BaseModel):
    """Who can be a member of a kind of group: these entity types, and selectors of these types."""

    entity_types: frozenset[EntityType]
    selector_types: frozenset[SelectorType] = Field(default=frozenset())

    def allows(self, *, entity_type: EntityType, selector_type: SelectorType | None) -> bool:
        """Whether an entity of this type (a selector of this type) can join."""
        if entity_type == EntityType.SELECTOR:
            return selector_type in self.selector_types
        return entity_type in self.entity_types

    def describe(self) -> str:
        """Who can join, in words: `people or email addresses`."""
        names = [_ENTITY_MEMBER_NAMES[t] for t in sorted(self.entity_types)]
        names += [_plural(_selector_member_name(t)) for t in sorted(self.selector_types)]
        return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"


_ENTITY_MEMBER_NAMES = {EntityType.PERSON: "people"}
_SELECTOR_MEMBER_NAME = {
    SelectorType.EMAIL: "email address",
    SelectorType.PHONE: "phone number",
    SelectorType.SOCIAL_HANDLE: "social handle",
}


def _selector_member_name(selector_type: SelectorType) -> str:
    return _SELECTOR_MEMBER_NAME.get(selector_type, selector_type.value.replace("_", " "))


def _plural(noun: str) -> str:
    return f"{noun}es" if noun.endswith("s") else f"{noun}s"


_PEOPLE = MemberTypes(entity_types=frozenset({EntityType.PERSON}))


class GroupBase(BaseModel):
    entity_id: str = Field(description="The entity node this detail belongs to")
    dataset_ids: list[str] = Field(min_length=1, description="Every dataset it was seen in (its entity's datasets)")
    kind: GroupKind
    key: str = Field(
        description="What identifies it in the data: List-Id, its address, a chat id; a uuid when nothing does"
    )
    platform: str | None = Field(default=None, description="email, telegram, slack, whatsapp, ...")
    description: str | None = Field(default=None, description="What the group is for, in an analyst's words")


class Group(GroupBase):
    """Group detail model for API responses."""

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "entity_id": "d60b3f97-8e24-4c1a-a5f3-172e9c4b80d6",
                "dataset_ids": ["0b6f2d4e-93a7-4c18-b5d0-6e1f7a28c394"],
                "kind": "email_group",
                "key": "dispatch@corvane.example",
                "platform": "email",
                "description": "Plans the weekly deliveries",
            }
        },
    }


class _GroupCreate(BaseModel):
    """Fields every kind of group takes."""

    member_types: ClassVar[MemberTypes] = _PEOPLE

    dataset_id: str = Field(description="Dataset this belongs to")
    name: str = Field(min_length=1, max_length=512)
    description: str | None = Field(default=None, description="What the group is for, in an analyst's words")
    member_ids: list[str] = Field(
        default_factory=list, description="Entities to add as members; ones this kind of group can't take are skipped"
    )
    evidence: str = Field(default="manual", description="Stored on each member_of edge, e.g. saved_community")


class EmailGroupCreate(_GroupCreate):
    """An email address that reaches several people: an alias, mailing list, distribution list or shared mailbox.

    Members are the people behind it or the addresses it reaches. `extract-relationships` creates these from
    list headers (`List-Id`) and `dl-…` addresses. The data rarely says who made one, so an owner is optional.
    """

    member_types: ClassVar[MemberTypes] = MemberTypes(
        entity_types=frozenset({EntityType.PERSON}), selector_types=frozenset({SelectorType.EMAIL})
    )

    kind: GroupKind = Field(default=GroupKind.EMAIL_GROUP)
    address: str = Field(min_length=3, description="The group's email address; it becomes the group's selector")


class ChatGroupCreate(_GroupCreate):
    """A group or channel on a messaging app (a family WhatsApp group, a Slack channel, a Telegram channel).

    The platform says which app. Members are people, or the phone numbers and handles seen in the chat.
    """

    member_types: ClassVar[MemberTypes] = MemberTypes(
        entity_types=frozenset({EntityType.PERSON}),
        selector_types=frozenset({SelectorType.PHONE, SelectorType.SOCIAL_HANDLE}),
    )

    kind: GroupKind = Field(default=GroupKind.CHAT_GROUP)
    platform: str = Field(min_length=1, description="The app: whatsapp, telegram, signal, slack, ...")
    chat_id: str | None = Field(default=None, description="The app's id for the chat, when the data gives it")


class ClubCreate(_GroupCreate):
    """A named group of people: a team, club, committee, band or league (the name says which). Members are people.

    A group labelled in text becomes one of these until an analyst says otherwise.
    """

    kind: GroupKind = Field(default=GroupKind.CLUB)


class AnalystSetCreate(_GroupCreate):
    """A set an analyst saved: a community, or people and selectors picked on the graph."""

    member_types: ClassVar[MemberTypes] = MemberTypes(
        entity_types=frozenset({EntityType.PERSON}), selector_types=frozenset(SelectorType)
    )

    kind: GroupKind = Field(default=GroupKind.ANALYST_SET)
    evidence: str = Field(default="analyst_set", description="Stored on each member_of edge, e.g. saved_community")


GROUP_MODELS: dict[GroupKind, type[_GroupCreate]] = {
    GroupKind.EMAIL_GROUP: EmailGroupCreate,
    GroupKind.CHAT_GROUP: ChatGroupCreate,
    GroupKind.CLUB: ClubCreate,
    GroupKind.ANALYST_SET: AnalystSetCreate,
}


def _group_kind_tag(value: Any) -> str | None:
    """The kind a create payload names, in any casing; no kind = an analyst set (the graph's Save as group)."""
    kind = value.get("kind") if isinstance(value, dict) else getattr(value, "kind", None)
    try:
        return GroupKind(kind or GroupKind.ANALYST_SET).value
    except ValueError:
        return None


GroupCreate = Annotated[
    Annotated[EmailGroupCreate, Tag(GroupKind.EMAIL_GROUP.value)]
    | Annotated[ChatGroupCreate, Tag(GroupKind.CHAT_GROUP.value)]
    | Annotated[ClubCreate, Tag(GroupKind.CLUB.value)]
    | Annotated[AnalystSetCreate, Tag(GroupKind.ANALYST_SET.value)],
    Discriminator(_group_kind_tag),
]
"""Create payload for any kind of group, chosen by `kind` (default `analyst_set`)."""


class GroupCreated(BaseModel):
    entity: Entity
    member_count: int = Field(description="Members added (entities this kind of group can't take are skipped)")


def group_kind_label(kind: GroupKind) -> str:
    """`email_group` -> `email group`."""
    return kind.value.replace("_", " ")


def check_member(*, kind: GroupKind, entity_type: EntityType, selector_type: SelectorType | None = None) -> None:
    """Refuse a member this kind of group can't take (a phone number in a club).

    Raises:
        ValueError: with a sentence naming who the kind does take.
    """
    member_types = GROUP_MODELS[kind].member_types
    if not member_types.allows(entity_type=entity_type, selector_type=selector_type):
        member = _selector_member_name(selector_type) if selector_type else entity_type.value
        raise ValueError(
            f"{with_article(group_kind_label(kind)).capitalize()} takes {member_types.describe()} as members, "
            f"not {with_article(member)}"
        )


def with_article(noun: str) -> str:
    """`email alias` -> `an email alias`."""
    return f"{'an' if noun[0] in 'aeiou' else 'a'} {noun}"


_COMMON_FIELDS = set(_GroupCreate.model_fields)


def group_kinds_reference() -> list[OntologyGroupKind]:
    """Every kind of group as the ontology page shows it, read from the models above."""
    return [
        OntologyGroupKind(
            kind=kind,
            label=group_kind_label(kind).capitalize(),
            description=" ".join((model.__doc__ or "").split()),
            member_entity_types=sorted(model.member_types.entity_types),
            member_selector_types=sorted(model.member_types.selector_types),
            fields=[
                OntologyGroupField(name=name, description=field.description or "", is_required=field.is_required())
                for name, field in model.model_fields.items()
                if name not in _COMMON_FIELDS and name != "kind"
            ],
            roles=list(GroupRole),
        )
        for kind, model in GROUP_MODELS.items()
    ]
