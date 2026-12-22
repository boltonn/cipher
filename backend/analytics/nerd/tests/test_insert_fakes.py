import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import insert_fakes as f  # noqa: E402  # ty: ignore[unresolved-import]

CAST = f.Cast(
    people=[f.Person(given="Greg", surname="Wexley")],
    orgs=["FedEx", "Quillbay Ltd"],
    places=["Denver"],
    address="12 Elm St\nDenver, CO 80202",
)


def spans(text: str) -> list[tuple[str, str]] | None:
    result = f.labelled(text, CAST)
    return result and [(result[0][s["start"] : s["end"]], s["label"]) for s in result[1]]


def test_untagged_cast_mentions_are_found_including_surname_first():
    assert spans("Hi Greg, FedEx sent it. -- Wexley, Greg") == [
        ("Greg", "person.name"),
        ("FedEx", "organization.name"),
        ("Wexley, Greg", "person.name"),
    ]


def test_tags_are_kept_and_titles_left_outside_the_span():
    assert spans("<per>Dr. Greg Wexley</per> at <org>FEDEX Support</org>, <loc>Denver</loc>") == [
        ("Greg Wexley", "person.name"),
        ("FEDEX Support", "organization.name"),
        ("Denver", "location.name"),
    ]


def test_names_inside_email_addresses_and_urls_are_not_labelled():
    assert spans("mail gwexley@fedex.com or greg.wexley@x.org") is None
    assert spans("Visit fedex.com/Denver") is None


def test_rows_with_bracketed_names_or_tags_outside_the_cast_are_dropped():
    assert spans("Dear <Greg Wexley>,") is None
    assert spans("<per>Greg Quorvath</per> wrote") is None


def test_unclosed_tags_are_dropped_and_the_name_still_found():
    assert spans("Thanks,\n<per>Greg Wexley\n<org>FedEx</org>") == [
        ("Greg Wexley", "person.name"),
        ("FedEx", "organization.name"),
    ]


PRODUCT_CAST = f.Cast(
    people=[f.Person(given="Greg", surname="Wexley")],
    orgs=["Razer", "Quillbay Ltd"],
    places=["Denver"],
    address="12 Elm St\nDenver, CO 80202",
    products=["Razer Blade 16"],
)


def product_spans(text: str) -> list[tuple[str, str]] | None:
    result = f.labelled(text, PRODUCT_CAST)
    return result and [(result[0][s["start"] : s["end"]], s["label"]) for s in result[1]]


def test_untagged_product_is_labelled_before_its_maker():
    assert product_spans("Your Razer Blade 16 from Razer shipped.") == [
        ("Razer Blade 16", "product.name"),
        ("Razer", "organization.name"),
    ]


def test_product_in_an_organization_tag_becomes_a_product():
    assert product_spans("Order: <org>Razer Blade 16</org>") == [("Razer Blade 16", "product.name")]


def test_product_cut_by_a_maker_tag_drops_the_row():
    assert product_spans("Order: <org>Razer</org> Blade 16") is None


def test_notes_routing_is_never_labelled_and_the_name_before_it_is():
    assert spans("To: Greg Wexley/HOU/ECT@ECT, <per>Wexley, Greg</per>/Corp/<org>FedEx</org>@ENRON") == [
        ("Greg Wexley", "person.name"),
        ("Wexley, Greg", "person.name"),
    ]
