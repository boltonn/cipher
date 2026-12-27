import pytest

from cipher.places.address_spans import LabelledSpan as Span, complete_addresses, find_us_addresses, repair_addresses

ADDRESS, PLACE, ORG = "location.address", "location.name", "organization.name"


def _spans(text: str, *pieces: tuple[str, str]) -> list[Span]:
    out, at = [], 0
    for surface, label in pieces:
        start = text.index(surface, at)
        out.append(Span(start, start + len(surface), label))
        at = start + len(surface)
    return out


def _surfaces(text: str, spans: list[Span]) -> list[tuple[str, str]]:
    return [(text[s.start : s.end], s.label) for s in spans]


@pytest.mark.parametrize(
    ("text", "pieces", "whole"),
    [
        (  # cut short: the house number left out
            "Visit 418 Larkmoor Street, Thistlebury, CA 94199 today",
            [("Larkmoor Street, Thistlebury, CA 94199", ADDRESS)],
            "418 Larkmoor Street, Thistlebury, CA 94199",
        ),
        (  # town and state tagged as place names
            "Office: 720 Quillfield Street #310\nFennowick, CA 94077",
            [("720 Quillfield Street #310", ADDRESS), ("Fennowick", PLACE), ("CA", PLACE)],
            "720 Quillfield Street #310\nFennowick, CA 94077",
        ),
        (  # run on into the next sentence
            "Wexlocorp is located at 2211 Larkmoor Drive, Fennowick, CA 94077 For security reasons",
            [("located at 2211 Larkmoor Drive, Fennowick, CA 94077 For", ADDRESS)],
            "2211 Larkmoor Drive, Fennowick, CA 94077",
        ),
        (  # the country after the ZIP and a ZIP+4 written with an en dash
            "418 Larkmoor St, Thistlebury, CA 94199–0418 · USA",
            [("418 Larkmoor St", ADDRESS), ("Thistlebury", PLACE)],
            "418 Larkmoor St, Thistlebury, CA 94199–0418 · USA",
        ),
    ],
)
def test_an_address_becomes_one_span_from_house_number_to_postcode(text, pieces, whole):
    assert _surfaces(text, repair_addresses(text, _spans(text, *pieces))) == [(whole, ADDRESS)]


def test_a_place_name_before_the_house_number_stays_a_place():
    text = "Commonwealth of Fennowick 2300 Larkmoor Drive, Thistlebury, VA 22999"
    spans = _spans(text, ("Commonwealth of Fennowick", PLACE), ("2300 Larkmoor Drive", ADDRESS), ("Thistlebury", PLACE))
    assert _surfaces(text, repair_addresses(text, spans)) == [
        ("Commonwealth of Fennowick", PLACE),
        ("2300 Larkmoor Drive, Thistlebury, VA 22999", ADDRESS),
    ]


def test_a_lone_place_name_is_left_alone():
    text = "We met in Thistlebury, CA last spring."
    spans = _spans(text, ("Thistlebury", PLACE), ("CA", PLACE))
    assert repair_addresses(text, spans) == spans


def test_an_unlabelled_us_address_is_found_and_replaces_its_place_names():
    text = "Wexlocorp, Inc.\n86 Larkmoor Pl, Fennowick, WA 98999\nUnsubscribe"
    spans = _spans(text, ("Wexlocorp, Inc.", ORG), ("Fennowick", PLACE), ("WA", PLACE))
    assert _surfaces(text, complete_addresses(text, spans)) == [
        ("Wexlocorp, Inc.", ORG),
        ("86 Larkmoor Pl, Fennowick, WA 98999", ADDRESS),
    ]


def test_find_us_addresses_needs_a_street_and_a_state_with_zip():
    assert find_us_addresses("Order 12345 shipped to CA 94199 on Friday.") == []
    text = "Mail: PO Box 913 or 14 Quillfield Ave, Thistlebury, DE 19998"
    assert _surfaces(text, find_us_addresses(text)) == [("14 Quillfield Ave, Thistlebury, DE 19998", ADDRESS)]


def test_a_lowercase_word_after_the_zip_is_not_a_state():
    text = "418 Larkmoor St, Thistlebury, CA 94199 or call us"
    spans = _spans(text, ("418 Larkmoor St", ADDRESS))
    assert _surfaces(text, repair_addresses(text, spans)) == [("418 Larkmoor St, Thistlebury, CA 94199", ADDRESS)]
