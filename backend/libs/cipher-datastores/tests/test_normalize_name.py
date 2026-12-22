import pytest

from cipher.datastores.postgres.utils import normalize_name, trim_name_span


@pytest.mark.parametrize(
    "variants",
    [
        ["Greg Wexley", "Greg Wexley's", "greg wexley’s", '"Greg Wexley"', "«Greg Wexley»", "'Greg Wexley'"],
        ["Roku, Inc.", "roku inc", "Roku Inc"],
        ["T. F. Wexley", "T.F. Wexley", "t f wexley", "TF Wexley"],
        ["O’Reilly", "O'Reilly", "O`Reilly"],
        ["Asia-Pacific", "Asia Pacific", "Asia–Pacific"],
        ["7-Eleven", "7‐Eleven"],
        ["Yahoo! Mail", "Yahoo Mail"],
        ["Indigo® Mastercard®", "Indigo Mastercard"],
        ["Simon&Schuster", "Simon & Schuster"],
        ["Acme Inc.'s", "Acme Inc", "Acme", "The Acme Corporation"],
        ["Corvana (no reply)", "Corvana", "Corvana - Do Not Reply"],
        ["ООО «Балтийская Логистика»", "Балтийская Логистика"],
        ["Lindqvist, Peter", "Peter Lindqvist"],
        ["Wexley, Greg E.", "Greg E Wexley"],
        ["Mr. Wexley", "Wexley"],
        ["insuri\U000e001dfy", "Insurify", "insuri\U000e0050fy"],
        ["Optima Tax Relief឴឴", "Optima Tax Relief"],
        [
            "Tallowmere Men's Soccer",
            "Tallowmere Mens Soccer",
            "Tallowmere Men’s Soccer",
            "Tallowmere Men's Soccer Team",
        ],
        ["Tallowmere Univ.", "TALLOWMERE UNIV", "Tallowmere University"],
        ["Wexley Intl Assn", "Wexley International Association"],
    ],
)
def test_formatting_variants_share_a_name_group(variants):
    assert len({normalize_name(v) for v in variants}) == 1


@pytest.mark.parametrize("name", ["Ник Уэксли", "王小明", "O'Neil", "Greg W", "Inc", "The", "Smith & Co", "Mr"])
def test_distinct_names_keep_their_letters(name):
    assert normalize_name(name).replace("'", "").replace(" ", "") == name.casefold().replace("'", "").replace(" ", "")


@pytest.mark.parametrize(
    ("surface", "kept"),
    [("Greg Wexley's", "Greg Wexley"), ('"Acme Inc."', "Acme Inc."), ("«Ник»", "Ник"), ("Greg W.", "Greg W.")],
)
def test_trim_name_span_keeps_the_name_as_written(surface, kept):
    start, end = trim_name_span(surface)
    assert surface[start:end] == kept


def test_line_breaks_are_word_breaks():
    """A name or address split over lines keeps its words apart."""
    assert normalize_name("4820 Walnut Street\n\nPittsburgh, PA 15213") == "4820 walnut street pittsburgh pa 15213"
    assert normalize_name("Acme\tCorp") == normalize_name("Acme Corp")


@pytest.mark.parametrize(
    ("value", "key"), [("Roku, Inc", "roku"), ("Newark, NJ", "newark nj"), ("Washington, DC", "washington dc")]
)
def test_comma_forms_that_are_not_people_keep_their_order(value, key):
    assert normalize_name(value) == key


def test_list_counter_is_not_part_of_the_key():
    """`Greg Wexley(2`: the counter NER glued on keys like the name itself."""
    assert normalize_name("Greg Wexley(2") == normalize_name("Greg Wexley") == "greg wexley"
