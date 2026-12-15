"""PII swap and BIO rows for training data built from real text."""

import random

import pytest
from nerd.data.bio_rows import rows, words_with_tags
from nerd.data.pii_swap import ADDRESS, ORG, PERSON, PLACE, Span, clean_spans, swap_text

pytest.importorskip("faker")


def _spans(text: str, *pairs: tuple[str, str]) -> list[Span]:
    found, pos = [], 0
    for surface, label in pairs:
        start = text.index(surface, pos)
        found.append(Span(start, start + len(surface), label))
        pos = start + len(surface)
    return found


def test_swap_keeps_shape_and_one_fake_per_name():
    text = (
        "Hi Greg,\nZoe WEXLEY and (Greg Wexley) met at Wexley Soccer Club, Inc. in Paris. Wexley's call: 302-555-0100."
    )
    spans = _spans(
        text,
        ("Greg", PERSON),
        ("Zoe WEXLEY", PERSON),
        ("Greg Wexley", PERSON),
        ("Wexley Soccer Club, Inc.", ORG),
        ("Paris", PLACE),
    )
    out, moved = swap_text(
        text, spans, rng=random.Random(3), given_names=frozenset({"greg", "zoe"}), common_words=frozenset()
    )
    surfaces = [out[s.start : s.end] for s in moved]
    assert "Wexley" not in out and "Greg" not in out and "555" not in out
    first, upper, full, org, place = surfaces
    assert upper.split()[1].isupper() and full.split()[0] == first and full.split()[1] == upper.split()[1].title()
    assert org.endswith("Soccer Club, Inc.") and place == "Paris" and "(" + full + ")" in out


def test_address_pieces_join_and_keep_their_form():
    text = "Send to 418 LARKMOOR ST APT 4B\nFENNOWICK VA 22999-0418 today"
    spans = clean_spans(text, _spans(text, ("418 LARKMOOR ST APT 4B", ADDRESS), ("FENNOWICK VA 22999-0418", ADDRESS)))
    out, moved = swap_text(text, spans, rng=random.Random(2), given_names=frozenset(), common_words=frozenset())
    (address,) = [out[s.start : s.end] for s in moved]
    assert address.isupper() and " ST APT " in address and "\n" in address and "LARKMOOR" not in address
    assert address[-10:-5].isdigit() and address[-5] == "-"


def test_rows_tag_whole_words_and_never_cut_a_span():
    text = "a (Greg Wexley) b\n\nc Zoe Wexley d"
    words = words_with_tags(text, _spans(text, ("Greg Wexley", PERSON), ("Zoe Wexley", PERSON)))
    assert [t for _, t, _ in words] == [
        "O",
        "B-person.name",
        "I-person.name",
        "O",
        "O",
        "B-person.name",
        "I-person.name",
        "O",
    ]
    assert [len(tokens) for tokens, _ in rows(words, max_words=6)] == [4, 4]
