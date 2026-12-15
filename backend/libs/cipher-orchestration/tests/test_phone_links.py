"""Phones from mail addressed to a person: which name a listed phone belongs to, and its kind."""

from collections import Counter
from types import SimpleNamespace

from cipher.orchestration.phone_links import _name_before, _names_person, agreed_kind
from cipher.schemas.graph.ontology import PhoneKind


def _name(surface: str, start: int, entity_id: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        surface_text=surface, start_offset=start, end_offset=start + len(surface), entity_id=entity_id
    )


def test_the_name_listed_before_the_phone_owns_it():
    """`Travelers: Greg Wexley … Home phone:` -- the last name before the number, close enough."""
    greg, dear = _name("Greg Wexley", 10, "p1"), _name("Greg", 400)
    assert _name_before([greg, dear], 120) is greg
    assert _name_before([greg], 400) is None  # too far
    assert _name_before([dear], 120) is None  # letterhead number above "Dear Greg"


def test_a_first_name_or_nickname_that_fits_counts():
    """`under the name Greg and phone number` names the recipient by first name."""
    assert _names_person(_name("Greg", 0), "p1", "Gregory Wexley")
    assert _names_person(_name("Greg Wexley", 0, "p1"), "p1", "Gregory Wexley")
    assert not _names_person(_name("Omar", 0), "p1", "Gregory Wexley")
    assert not _names_person(_name("Greg Quillfield", 0, "p2"), "p1", "Gregory Wexley")


def test_kind_needs_two_in_three_labels():
    """Labels must agree: two homes and a mobile say home; one of each says nothing."""
    assert agreed_kind(Counter(home=2, mobile=1)) is PhoneKind.HOME
    assert agreed_kind(Counter(home=1, mobile=1)) is None
    assert agreed_kind(Counter()) is None
