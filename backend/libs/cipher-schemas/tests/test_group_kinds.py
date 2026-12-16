import re

import pytest
from pydantic import TypeAdapter, ValidationError

from cipher.schemas.graph.group import (
    DISTRIBUTION_LIST_PATTERN,
    AnalystSetCreate,
    ChatGroupCreate,
    ClubCreate,
    EmailGroupCreate,
    GroupCreate,
    check_member,
    group_kinds_reference,
)
from cipher.schemas.graph.ontology import EntityType, GroupKind, RelationshipType, SelectorType, validate_relationship

_create = TypeAdapter(GroupCreate)
_BASE = {"datasetId": "d1", "name": "Wexley five-a-side"}


def test_kind_picks_the_model_in_either_casing() -> None:
    email = _create.validate_python({**_BASE, "kind": "emailGroup", "address": "team-ops@example.com"})
    assert isinstance(email, EmailGroupCreate)
    assert isinstance(_create.validate_python({**_BASE, "kind": "club"}), ClubCreate)
    assert isinstance(_create.validate_python({**_BASE, "kind": "chat_group", "platform": "whatsapp"}), ChatGroupCreate)


def test_no_kind_is_an_analyst_set() -> None:
    group = _create.validate_python(_BASE)
    assert isinstance(group, AnalystSetCreate)
    assert group.evidence == "analyst_set"


def test_each_kind_requires_its_own_fields() -> None:
    with pytest.raises(ValidationError, match="address"):
        _create.validate_python({**_BASE, "kind": "emailGroup"})
    with pytest.raises(ValidationError, match="platform"):
        _create.validate_python({**_BASE, "kind": "chatGroup"})
    with pytest.raises(ValidationError):
        _create.validate_python({**_BASE, "kind": "mailingList", "address": "list@example.com"})


def test_members_follow_the_kind() -> None:
    check_member(kind=GroupKind.CLUB, entity_type=EntityType.PERSON)
    check_member(kind=GroupKind.EMAIL_GROUP, entity_type=EntityType.SELECTOR, selector_type=SelectorType.EMAIL)
    check_member(kind=GroupKind.CHAT_GROUP, entity_type=EntityType.SELECTOR, selector_type=SelectorType.PHONE)
    with pytest.raises(ValueError, match="A club takes people as members, not a phone number"):
        check_member(kind=GroupKind.CLUB, entity_type=EntityType.SELECTOR, selector_type=SelectorType.PHONE)
    with pytest.raises(ValueError, match="An email group takes people or email addresses as members"):
        check_member(kind=GroupKind.EMAIL_GROUP, entity_type=EntityType.SELECTOR, selector_type=SelectorType.PHONE)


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


def test_distribution_list_pattern_matches_the_sql_cleanup() -> None:
    assert re.match(DISTRIBUTION_LIST_PATTERN, "DL_Portland@example.com", re.IGNORECASE)
    assert not re.match(DISTRIBUTION_LIST_PATTERN, "dlee@example.com", re.IGNORECASE)


def test_reference_reads_the_models() -> None:
    kinds = {k.kind: k for k in group_kinds_reference()}
    assert set(kinds) == set(GroupKind)
    email = kinds[GroupKind.EMAIL_GROUP]
    assert email.description.startswith("An email address that reaches several people")
    assert [(f.name, f.is_required) for f in email.fields] == [("address", True)]
    assert kinds[GroupKind.CLUB].member_selector_types == []
    assert [f.name for f in kinds[GroupKind.CHAT_GROUP].fields] == ["platform", "chat_id"]
