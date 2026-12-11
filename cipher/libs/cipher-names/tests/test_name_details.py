import pytest

from cipher.names import compare_names, parse_name
from cipher.names.compare import Level


@pytest.mark.parametrize(
    ("a", "b", "level"),
    [
        ("TF Wexley", "Theodore F Wexley", Level.EXACT),
        ("Owen C Tolliver", "Owen D Tolliver", Level.CONFLICT),
        ("Greg C Wexley", "Gregory C Wexley", Level.EXACT),
        ("Donald Trump Jr", "Donald Trump", Level.MODERATE),
        ("Donald Trump Jr", "Donald Trump Sr", Level.CONFLICT),
        ("Ivan Petrovich Sidorov", "Ivan Sergeyevich Sidorov", Level.CONFLICT),
        ("Ivan Petrovich Sidorov", "Ivan Sidorov", Level.EXACT),
        ("Mr. Wexley", "Greg Wexley", Level.MODERATE),
        ("Mr. Wexley", "Ms. Wexley", Level.CONFLICT),
        ("Mary Smith-Jones", "Mary Smith", Level.STRONG),
    ],
)
def test_name_details(a, b, level):
    assert compare_names(a, b).level == level


def test_lone_word_is_a_surname_when_the_data_says_so():
    assert compare_names("Wexley", "Greg Wexley").level == Level.NONE
    assert compare_names("Wexley", "Greg Wexley", surname_words=frozenset({"wexley"})).level == Level.MODERATE


@pytest.mark.parametrize(
    ("name", "given", "patronymic", "surname"),
    [
        ("TF Wexley", ("t",), None, "wexley"),
        ("GREG WEXLEY", ("greg",), None, "wexley"),
        ("Ahmed bin Khalid Al-Saud", ("ahmed",), "khalid", "saud"),
        ("Sidorov Ivan Petrovich", ("ivan",), "petrovich", "sidorov"),
        ("Hans Dietrich Wexley", ("hans",), None, "wexley"),
    ],
)
def test_parse_shapes(name, given, patronymic, surname):
    parsed = parse_name(name)
    assert (parsed.given, parsed.patronymic, parsed.primary_surname) == (given, patronymic, surname)
