"""PII swap and BIO rows for training data built from real text."""

import random

import pytest
from nerd.data.bio_rows import rows, words_with_tags
from nerd.data.pii_swap import ADDRESS, ORG, PERSON, PLACE, Span, clean_spans, org_key, swap_text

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
    assert [(w, t) for w, t, _ in words] == [
        ("a", "O"),
        ("(", "O"),
        ("Greg", "B-person.name"),
        ("Wexley", "I-person.name"),
        (")", "O"),
        ("b", "O"),
        ("c", "O"),
        ("Zoe", "B-person.name"),
        ("Wexley", "I-person.name"),
        ("d", "O"),
    ]
    assert [len(tokens) for tokens, _ in rows(words, max_words=7)] == [6, 4]


def test_address_stops_before_a_copyright_line():
    text = "418 Larkmoor St, Thistlebury, CA 94199\n©2026 Wexley Media"
    (span,) = clean_spans(text, [Span(0, len(text) - 12, ADDRESS)])
    assert text[span.start : span.end] == "418 Larkmoor St, Thistlebury, CA 94199"


def test_city_named_like_its_state_keeps_the_street():
    text = "230 Larkmoor Avenue South, New York, NY 10003"
    out, _ = swap_text(
        text, [Span(0, len(text), ADDRESS)], rng=random.Random(2), given_names=frozenset(), common_words=frozenset()
    )
    street, town, state_zip = out.split(", ")
    assert street.endswith(" Avenue South") and "Larkmoor" not in street
    assert town != "New York" and state_zip[:2] != "NY" and state_zip[3:].isdigit()


def test_public_organizations_stay_and_private_ones_are_swapped():
    text = "Your Wexley Fitness pass and your FedEx tracking number"
    spans = _spans(text, ("Wexley Fitness", ORG), ("FedEx", ORG))
    out, moved = swap_text(
        text,
        spans,
        rng=random.Random(4),
        given_names=frozenset(),
        common_words=frozenset({"fitness"}),
        public_orgs=frozenset({org_key("FedEx, Inc.")}),
    )
    private, public = [out[s.start : s.end] for s in moved]
    assert public == "FedEx" and private.endswith(" Fitness") and "Wexley" not in private


def test_org_labelled_once_is_labelled_everywhere_it_stands_alone() -> None:
    from nerd.data.pii_swap import consistent_orgs

    text = "Wexlocorp shipped it. Track it at wexlocorp.com or @Wexlocorp. Thanks, Wexlocorp Pay team. Wexlocorp!"
    spans = [Span(0, 9, ORG)]
    added = sorted((text[s.start : s.end], s.start) for s in consistent_orgs(text, spans))
    assert added == [("Wexlocorp", 0), ("Wexlocorp", text.rindex("Wexlocorp"))]


def test_corpus_org_names_need_share_and_skip_common_words() -> None:
    from nerd.data.pii_swap import corpus_org_names

    labelled = [("Order from Quillbay today. Target hit.", [Span(11, 19, ORG), Span(27, 33, ORG)])] * 12
    labelled += [("Quillbay again", [])] * 20
    assert corpus_org_names(labelled, common_words=frozenset({"target"})) == frozenset({"Quillbay"})
    assert corpus_org_names(labelled, common_words=frozenset(), min_share=0.5) == frozenset({"Target"})
