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
    from nerd.data.pii_swap import consistent_names

    text = "Wexlocorp shipped it. Track it at wexlocorp.com or @Wexlocorp. Thanks, Wexlocorp Pay team. Wexlocorp!"
    spans = [Span(0, 9, ORG)]
    added = sorted((text[s.start : s.end], s.start) for s in consistent_names(text, spans))
    assert added == [("Wexlocorp", 0), ("Wexlocorp", text.rindex("Wexlocorp"))]


def test_corpus_names_need_share_and_skip_common_words() -> None:
    from nerd.data.pii_swap import corpus_names

    labelled = [("Order from Quillbay today. Target hit.", [Span(11, 19, ORG), Span(27, 33, ORG)])] * 12
    labelled += [("Quillbay again", [])] * 20
    assert corpus_names(labelled, common_words=frozenset({"target"})) == frozenset({"Quillbay"})
    assert corpus_names(labelled, common_words=frozenset(), min_share=0.5) == frozenset({"Target"})


def test_relabel_orgs_follows_the_verdicts_and_drops_non_names() -> None:
    from nerd.data.pii_swap import ORG, PERSON, PRODUCT, Span, relabel_orgs

    text = "Quillbay Drift from Quillbay, Greg Wexley, Billing"
    spans = [Span(0, 14, ORG), Span(20, 28, ORG), Span(30, 41, ORG), Span(43, 50, ORG)]
    kinds = {"Quillbay Drift": "product", "Quillbay": "organization", "Greg Wexley": "person", "Billing": "not_a_name"}
    assert [(text[s.start : s.end], s.label) for s in relabel_orgs(text, spans, kinds=kinds)] == [
        ("Quillbay Drift", PRODUCT),
        ("Quillbay", ORG),
        ("Greg Wexley", PERSON),
    ]


def test_products_are_made_consistent_before_their_maker(monkeypatch: pytest.MonkeyPatch) -> None:
    from pathlib import Path

    from nerd.data.pii_swap import ORG, PRODUCT, Span

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from synth import consistent  # ty: ignore[unresolved-import]

    text = "Your Quillbay Drift shipped. Quillbay Drift support: Quillbay."
    spans = consistent(text, [Span(5, 19, PRODUCT)], orgs=frozenset({"Quillbay"}), products=frozenset())
    assert sorted((text[s.start : s.end], s.start, s.label) for s in spans) == [
        ("Quillbay", 53, ORG),
        ("Quillbay Drift", 5, PRODUCT),
        ("Quillbay Drift", 29, PRODUCT),
    ]


def test_chunks_and_translations_share_their_source_texts_split() -> None:
    from nerd.data.bio_rows import split_of

    source_ids = [f"text-{i}" for i in range(400)]
    assert {split_of(f"{i}:0") for i in source_ids} == {"train", "val"}
    for i in source_ids:
        assert split_of(f"{i}:0") == split_of(f"{i}:7") == split_of(f"{i}:rus:0") == split_of(f"{i}:zho:3")


def test_names_are_cut_at_notes_routing_and_split_at_column_gaps():
    text = "To: Greg Wexley/HOU/ECT@ECT, Zoe Wexley@ENRON\nWEXLEY, GREG      ZOE WEXLEY"

    def span(value: str, label: str) -> Span:
        start = text.index(value)
        return Span(start, start + len(value), label)

    spans = [
        span("Greg Wexley/HOU/ECT@ECT", PERSON),
        span("Zoe Wexley@ENRON", PERSON),
        span("WEXLEY, GREG      ZOE WEXLEY", PERSON),
        span("/HOU/ECT", ORG),
    ]
    assert [text[s.start : s.end] for s in clean_spans(text, spans)] == [
        "Greg Wexley",
        "Zoe Wexley",
        "WEXLEY, GREG",
        "ZOE WEXLEY",
    ]


def test_a_company_name_labelled_as_a_product_becomes_an_organization() -> None:
    from nerd.data.pii_swap import ORG, PRODUCT, Span, relabel_orgs

    text = "Pay with your Quillpay account or Quillpay Cloud."
    spans = [Span(14, 22, PRODUCT), Span(34, 48, PRODUCT)]
    kinds = {"Quillpay": "organization", "Quillpay Cloud": "product"}
    assert [(text[s.start : s.end], s.label) for s in relabel_orgs(text, spans, kinds=kinds)] == [
        ("Quillpay", ORG),
        ("Quillpay Cloud", PRODUCT),
    ]


@pytest.mark.parametrize(
    ("surface", "label", "kept"),
    [
        ("Greg....sorry", PERSON, "Greg"),
        ("Greg Wexley.......Millbrook", PERSON, "Greg Wexley"),
        ("Wexley…we", PERSON, "Wexley"),
        ("....Wexley", PERSON, "Wexley"),
        ("Hilltop Suites...$77.00", ORG, "Hilltop Suites"),
        ("Greg Wexley2", PERSON, "Greg Wexley"),
        ("Fennow3", ORG, "Fennow3"),
        ("G. W. Wexley", PERSON, "G. W. Wexley"),
    ],
)
def test_names_end_at_dot_runs_and_lose_glued_digits(surface, label, kept):
    text = f"Hey {surface} and more"
    start = text.index(surface)
    spans = clean_spans(text, [Span(start, start + len(surface), label)])
    assert [text[s.start : s.end] for s in spans] == [kept]


def test_a_known_company_name_is_labelled_before_capitalised_words_but_products_stay_whole(monkeypatch):
    from pathlib import Path

    from nerd.data.pii_swap import PRODUCT

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from synth import consistent  # ty: ignore[unresolved-import]

    text = "Read the Quillpay Privacy Statement, then order a Quillpay Debit Card."
    spans = consistent(text, [], orgs=frozenset({"Quillpay"}), products=frozenset({"Quillpay Debit Card"}))
    assert sorted((text[s.start : s.end], s.label) for s in spans) == [
        ("Quillpay", ORG),
        ("Quillpay Debit Card", PRODUCT),
    ]


@pytest.mark.parametrize(
    ("text", "places"),
    [
        ("Thistlebury, CA", ["Thistlebury", "CA"]),
        ("Thistlebury, CA, USA", ["Thistlebury", "CA", "USA"]),
        ("Сан-Антонио, Техас", ["Сан-Антонио", "Техас"]),
        ("سان أنطونيو، تكساس", ["سان أنطونيو", "تكساس"]),
        ("East Tower, Community Room", ["East Tower, Community Room"]),
        ("CA", ["CA"]),
    ],
)
def test_a_city_and_its_state_or_country_are_separate_places(monkeypatch, text, places):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from synth import split_regions  # ty: ignore[unresolved-import]

    assert [text[s.start : s.end] for s in split_regions(text, [Span(0, len(text), PLACE)])] == places
    assert split_regions(text, [Span(0, len(text), ADDRESS)]) == [Span(0, len(text), ADDRESS)]


def test_dotted_abbreviations_keep_their_last_dot():
    words = [
        w for w, _, _ in words_with_tags("The (U.S.) team left Washington, D.C., for the U.S. Then J. Wexley.", [])
    ]
    assert words == [
        *("The", "(", "U.S.", ")", "team", "left", "Washington", ",", "D.C.", ",", "for", "the", "U.S."),
        *("Then", "J", ".", "Wexley", "."),
    ]


def test_a_fake_company_never_reads_as_a_bare_surname_pair(monkeypatch):
    from nerd.data import pii_swap

    monkeypatch.setattr(pii_swap, "brand_word", lambda rng: "Quillbrand")
    fakes = {
        pii_swap.DocSwapper(rng=random.Random(seed), given_names=frozenset(), common_words=frozenset()).organization(
            "Fennow Larkmoor"
        )
        for seed in range(20)
    }
    assert fakes == {"Quillbrand Quillbrand"}


@pytest.mark.parametrize(
    ("text", "labelled", "people"),
    [
        ("To: Wexley, Greg; Fennow, Zoe T.", ["Wexley", "Greg"], ["Wexley, Greg", "Fennow, Zoe T."]),
        ("Wexley III, Greg <gwexley04@example.com>", ["Wexley"], ["Wexley III, Greg"]),
        ("Thanks, Greg <gwexley04@example.com>", ["Greg"], ["Greg"]),
        ("We saw Wexley, Greg and Zoe there", ["Wexley", "Greg", "Zoe"], ["Wexley", "Greg", "Zoe"]),
        ("To: Quillpay, Inc; Thistlebury, Texas; done", [], []),
    ],
)
def test_a_listed_surname_first_name_is_one_person(monkeypatch, text, labelled, people):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from synth import join_surname_first  # ty: ignore[unresolved-import]

    spans = _spans(text, *((name, PERSON) for name in labelled))
    assert [text[s.start : s.end] for s in join_surname_first(text, spans)] == people
