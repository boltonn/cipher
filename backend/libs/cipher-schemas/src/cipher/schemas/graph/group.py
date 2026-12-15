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
    SelectorSubtype,
    SelectorType,
)

_DISTRIBUTION_LIST_RE = re.compile(r"^dl[-_]", re.IGNORECASE)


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
        names += [_SELECTOR_MEMBER_NAMES.get(t, f"{t.value.replace('_', ' ')}s") for t in sorted(self.selector_types)]
        return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"


_ENTITY_MEMBER_NAMES = {EntityType.PERSON: "people"}
_SELECTOR_MEMBER_NAMES = {
    SelectorType.EMAIL: "email addresses",
    SelectorType.PHONE: "phone numbers",
    SelectorType.SOCIAL_HANDLE: "social handles",
}
_PEOPLE = MemberTypes(entity_types=frozenset({EntityType.PERSON}))


class GroupSelector(BaseModel):
    """A group's own address or handle, as typed; the API normalizes it before linking."""

    selector_type: SelectorType
    raw_value: str
    selector_subtype: SelectorSubtype | None = Field(default=None)


class GroupBase(BaseModel):
    entity_id: str = Field(description="The entity node this detail belongs to")
    dataset_id: str | None = Field(default=None)
    kind: GroupKind
    key: str = Field(
        description="What identifies it in the data: List-Id, its address, a chat id; a uuid when nothing does"
    )
    platform: str | None = Field(default=None, description="email, telegram, slack, whatsapp, ...")
    description: str | None = Field(default=None)


class Group(GroupBase):
    model_config = {"from_attributes": True}


class _GroupCreate(BaseModel):
    """Fields every kind of group takes."""

    member_types: ClassVar[MemberTypes] = _PEOPLE

    dataset_id: str = Field(description="Dataset this belongs to")
    name: str = Field(min_length=1, max_length=512)
    description: str | None = Field(default=None)
    member_ids: list[str] = Field(
        default_factory=list, description="Entities to add as members; ones this kind of group can't take are skipped"
    )
    evidence: str = Field(default="manual", description="Stored on each member_of edge, e.g. saved_community")

    def own_selector(self) -> GroupSelector | None:
        """The group's own address or handle, linked by `has_selector` and used as its key; None if it has none."""
        return None

    def group_platform(self) -> str | None:
        """email, telegram, ...; None when the kind has no platform."""
        return getattr(self, "platform", None)

    def group_key(self) -> str | None:
        """What identifies it in the data when it has no selector (a chat id); None = a fresh uuid."""
        return getattr(self, "chat_id", None)


class _EmailGroupCreate(_GroupCreate):
    member_types: ClassVar[MemberTypes] = MemberTypes(
        entity_types=frozenset({EntityType.PERSON}), selector_types=frozenset({SelectorType.EMAIL})
    )

    address: str = Field(min_length=3, description="The group's email address; it becomes the group's selector")

    def own_selector(self) -> GroupSelector:
        """Its email address."""
        return GroupSelector(selector_type=SelectorType.EMAIL, raw_value=self.address)

    def group_platform(self) -> str:
        """Always email."""
        return "email"


class EmailAliasCreate(_EmailGroupCreate):
    """An email address that forwards to a few named inboxes (`team-ops@acme.com`).

    Members are the addresses it expands to, or the people behind them. The data rarely says who made it,
    so an owner is optional.
    """

    kind: GroupKind = Field(default=GroupKind.EMAIL_ALIAS)


class MailingListCreate(_EmailGroupCreate):
    """A mailing list people subscribe and post to (a `List-Id` header, a Google Group).

    Members are the posters and subscribers, as addresses or people. `extract-relationships` creates these
    from list headers.
    """

    kind: GroupKind = Field(default=GroupKind.MAILING_LIST)


class DistributionListCreate(_EmailGroupCreate):
    """A company distribution list (an Exchange `dl-finance@...` address). Members are usually unknown."""

    kind: GroupKind = Field(default=GroupKind.DISTRIBUTION_LIST)


class SharedMailboxCreate(_GroupCreate):
    """One inbox several people read and answer from (`support@acme.com`). Members are the people with access."""

    kind: GroupKind = Field(default=GroupKind.SHARED_MAILBOX)
    address: str = Field(min_length=3, description="The mailbox's email address; it becomes the group's selector")

    def own_selector(self) -> GroupSelector:
        """Its email address."""
        return GroupSelector(selector_type=SelectorType.EMAIL, raw_value=self.address)

    def group_platform(self) -> str:
        """Always email."""
        return "email"


class ChatGroupCreate(_GroupCreate):
    """A group chat on a messaging app (a family WhatsApp group, a Slack channel).

    Members are people, or the phone numbers and handles seen in the chat.
    """

    member_types: ClassVar[MemberTypes] = MemberTypes(
        entity_types=frozenset({EntityType.PERSON}),
        selector_types=frozenset({SelectorType.PHONE, SelectorType.SOCIAL_HANDLE}),
    )

    kind: GroupKind = Field(default=GroupKind.CHAT_GROUP)
    platform: str = Field(min_length=1, description="The app: whatsapp, telegram, signal, slack, ...")
    chat_id: str | None = Field(default=None, description="The app's id for the chat, when the data gives it")


class BroadcastChannelCreate(_GroupCreate):
    """A one-to-many channel people follow (a public Telegram channel).

    Members are subscribers, as people or handles; the owner posts.
    """

    member_types: ClassVar[MemberTypes] = MemberTypes(
        entity_types=frozenset({EntityType.PERSON}), selector_types=frozenset({SelectorType.SOCIAL_HANDLE})
    )

    kind: GroupKind = Field(default=GroupKind.BROADCAST_CHANNEL)
    platform: str = Field(min_length=1, description="The app: telegram, whatsapp, ...")
    handle: str | None = Field(
        default=None, description="The channel's public handle (`@acmenews`); it becomes the group's selector"
    )

    def own_selector(self) -> GroupSelector | None:
        """Its public handle, when known."""
        if not self.handle:
            return None
        subtype = next((s for s in SelectorSubtype if s.value == self.platform.lower()), None)
        return GroupSelector(selector_type=SelectorType.SOCIAL_HANDLE, raw_value=self.handle, selector_subtype=subtype)


class ClubCreate(_GroupCreate):
    """People who meet or play together: a rec sports team, a cooking club, a book group. Members are people."""

    kind: GroupKind = Field(default=GroupKind.CLUB)


class AnalystSetCreate(_GroupCreate):
    """A set an analyst saved: a community, or people and selectors picked on the graph."""

    member_types: ClassVar[MemberTypes] = MemberTypes(
        entity_types=frozenset({EntityType.PERSON}), selector_types=frozenset(SelectorType)
    )

    kind: GroupKind = Field(default=GroupKind.ANALYST_SET)
    evidence: str = Field(default="analyst_set", description="Stored on each member_of edge, e.g. saved_community")


GROUP_MODELS: dict[GroupKind, type[_GroupCreate]] = {
    GroupKind.EMAIL_ALIAS: EmailAliasCreate,
    GroupKind.MAILING_LIST: MailingListCreate,
    GroupKind.DISTRIBUTION_LIST: DistributionListCreate,
    GroupKind.SHARED_MAILBOX: SharedMailboxCreate,
    GroupKind.CHAT_GROUP: ChatGroupCreate,
    GroupKind.BROADCAST_CHANNEL: BroadcastChannelCreate,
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
    Annotated[EmailAliasCreate, Tag(GroupKind.EMAIL_ALIAS.value)]
    | Annotated[MailingListCreate, Tag(GroupKind.MAILING_LIST.value)]
    | Annotated[DistributionListCreate, Tag(GroupKind.DISTRIBUTION_LIST.value)]
    | Annotated[SharedMailboxCreate, Tag(GroupKind.SHARED_MAILBOX.value)]
    | Annotated[ChatGroupCreate, Tag(GroupKind.CHAT_GROUP.value)]
    | Annotated[BroadcastChannelCreate, Tag(GroupKind.BROADCAST_CHANNEL.value)]
    | Annotated[ClubCreate, Tag(GroupKind.CLUB.value)]
    | Annotated[AnalystSetCreate, Tag(GroupKind.ANALYST_SET.value)],
    Discriminator(_group_kind_tag),
]
"""Create payload for any kind of group, chosen by `kind` (default `analyst_set`)."""


class GroupCreated(BaseModel):
    entity: Entity
    member_count: int = Field(description="Members added (entities this kind of group can't take are skipped)")


def group_kind_label(kind: GroupKind) -> str:
    """`email_alias` -> `email alias`."""
    return kind.value.replace("_", " ")


def check_member(*, kind: GroupKind, entity_type: EntityType, selector_type: SelectorType | None = None) -> None:
    """Refuse a member this kind of group can't take (a phone number in a club).

    Raises:
        ValueError: with a sentence naming who the kind does take.
    """
    member_types = GROUP_MODELS[kind].member_types
    if not member_types.allows(entity_type=entity_type, selector_type=selector_type):
        member = selector_type.value.replace("_", " ") if selector_type else entity_type.value
        raise ValueError(
            f"A {group_kind_label(kind)} takes {member_types.describe()} as members, not {_article(member)}"
        )


def _article(noun: str) -> str:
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
