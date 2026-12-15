import pytest
from pydantic import TypeAdapter, ValidationError

from cipher.schemas.graph.group import (
    AnalystSetCreate,
    BroadcastChannelCreate,
    ChatGroupCreate,
    ClubCreate,
    EmailAliasCreate,
    GroupCreate,
    check_member,
    group_kinds_reference,
)
from cipher.schemas.graph.ontology import (
    EntityType,
    GroupKind,
    RelationshipType,
    SelectorSubtype,
    SelectorType,
    validate_relationship,
)

_create = TypeAdapter(GroupCreate)
_BASE = {"datasetId": "d1", "name": "Wexley five-a-side"}


def test_kind_picks_the_model_in_either_casing() -> None:
    alias = _create.validate_python({**_BASE, "kind": "emailAlias", "address": "team-ops@example.com"})
    assert isinstance(alias, EmailAliasCreate)
    assert isinstance(_create.validate_python({**_BASE, "kind": "club"}), ClubCreate)
    assert isinstance(_create.validate_python({**_BASE, "kind": "chat_group", "platform": "whatsapp"}), ChatGroupCreate)


def test_no_kind_is_an_analyst_set() -> None:
    group = _create.validate_python(_BASE)
    assert isinstance(group, AnalystSetCreate)
    assert group.evidence == "analyst_set"


def test_each_kind_requires_its_own_fields() -> None:
    with pytest.raises(ValidationError, match="address"):
        _create.validate_python({**_BASE, "kind": "emailAlias"})
    with pytest.raises(ValidationError, match="platform"):
        _create.validate_python({**_BASE, "kind": "chatGroup"})
    with pytest.raises(ValidationError):
        _create.validate_python({**_BASE, "kind": "notAKind"})


def test_own_selector_and_key() -> None:
    alias = EmailAliasCreate(dataset_id="d1", name="Ops", address="team-ops@example.com")
    own = alias.own_selector()
    assert (own.selector_type, own.raw_value, alias.group_platform()) == (
        SelectorType.EMAIL,
        "team-ops@example.com",
        "email",
    )
    channel = BroadcastChannelCreate(dataset_id="d1", name="News", platform="Telegram", handle="@wexleynews")
    assert channel.own_selector().selector_subtype == SelectorSubtype.TELEGRAM
    assert BroadcastChannelCreate(dataset_id="d1", name="News", platform="telegram").own_selector() is None
    chat = ChatGroupCreate(dataset_id="d1", name="Family", platform="whatsapp", chat_id="12036304@g.us")
    assert chat.own_selector() is None and chat.group_key() == "12036304@g.us"


def test_members_follow_the_kind() -> None:
    check_member(kind=GroupKind.CLUB, entity_type=EntityType.PERSON)
    check_member(kind=GroupKind.EMAIL_ALIAS, entity_type=EntityType.SELECTOR, selector_type=SelectorType.EMAIL)
    check_member(kind=GroupKind.CHAT_GROUP, entity_type=EntityType.SELECTOR, selector_type=SelectorType.PHONE)
    with pytest.raises(ValueError, match="A club takes people as members, not a phone"):
        check_member(kind=GroupKind.CLUB, entity_type=EntityType.SELECTOR, selector_type=SelectorType.PHONE)
    with pytest.raises(ValueError, match="people or email addresses"):
        check_member(kind=GroupKind.EMAIL_ALIAS, entity_type=EntityType.SELECTOR, selector_type=SelectorType.PHONE)
    with pytest.raises(ValueError):
        check_member(kind=GroupKind.SHARED_MAILBOX, entity_type=EntityType.SELECTOR, selector_type=SelectorType.EMAIL)


def test_selector_members_only_into_groups() -> None:
    member_of = RelationshipType.MEMBER_OF
    validate_relationship(relationship_type=member_of, src_type=EntityType.SELECTOR, dst_type=EntityType.GROUP)
    with pytest.raises(ValueError):
        validate_relationship(
            relationship_type=member_of, src_type=EntityType.SELECTOR, dst_type=EntityType.ORGANIZATION
        )


def test_group_roles() -> None:
    member_of = RelationshipType.MEMBER_OF
    validate_relationship(
        relationship_type=member_of, src_type=EntityType.PERSON, dst_type=EntityType.GROUP, role="owner"
    )
    with pytest.raises(ValueError, match="role must be one of"):
        validate_relationship(
            relationship_type=member_of, src_type=EntityType.PERSON, dst_type=EntityType.GROUP, role="captain"
        )
    with pytest.raises(ValueError, match="take no role"):
        validate_relationship(
            relationship_type=member_of, src_type=EntityType.PERSON, dst_type=EntityType.ORGANIZATION, role="owner"
        )
    validate_relationship(
        relationship_type=RelationshipType.FAMILY_OF,
        src_type=EntityType.PERSON,
        dst_type=EntityType.PERSON,
        role="parent",
    )


def test_reference_reads_the_models() -> None:
    kinds = {k.kind: k for k in group_kinds_reference()}
    assert set(kinds) == set(GroupKind)
    alias = kinds[GroupKind.EMAIL_ALIAS]
    assert alias.description.startswith("An email address that forwards")
    assert [(f.name, f.is_required) for f in alias.fields] == [("address", True)]
    assert kinds[GroupKind.CLUB].member_selector_types == []
    assert [f.name for f in kinds[GroupKind.CHAT_GROUP].fields] == ["platform", "chat_id"]
