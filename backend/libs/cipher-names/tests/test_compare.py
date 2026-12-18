"""Culture-aware name comparison."""

import pytest

from cipher.names.compare import Level, compare_names
from cipher.names.culture import Culture


def test_identical():
    """Same string -> EXACT."""
    assert compare_names("Greg Wexley", "Greg Wexley").level is Level.EXACT


def test_folded_equal():
    """Case/diacritic-only difference -> EXACT."""
    assert compare_names("JOSÉ GARCÍA", "jose garcia", culture=Culture.HISPANIC).level is Level.EXACT


def test_cross_script_translit_equal():
    """A Cyrillic name and its romanization -> at least STRONG."""
    assert compare_names("Иван Петров", "Ivan Petrov").level >= Level.STRONG


def test_nickname_same_surname():
    """Nickname + same surname -> STRONG."""
    assert compare_names("Bob Wexley", "Robert Wexley").level is Level.STRONG


def test_initial_same_surname():
    """Initial vs full given, same surname -> STRONG."""
    assert compare_names("J. Wexley", "James Wexley").level is Level.STRONG


def test_patronymic_dropped_still_matches():
    """Slavic: full tria nomina vs given+surname -> STRONG (patronymic ignored)."""
    c = compare_names("Vladimir Vladimirovich Putin", "Vladimir Putin", culture=Culture.EAST_SLAVIC)
    assert c.level >= Level.STRONG


def test_gendered_surname_pair():
    """Slavic gendered surname forms are treated as the same surname."""
    c = compare_names("Ivan Kuznetsov", "Ivana Kuznetsova", culture=Culture.EAST_SLAVIC)
    assert c.components["surname"] in {"gendered", "exact"}


def test_hispanic_dropped_maternal_surname():
    """Paternal surname match with maternal dropped -> STRONG."""
    c = compare_names("José García Hernández", "José García", culture=Culture.HISPANIC)
    assert c.level >= Level.STRONG


def test_different_surname_and_given_is_conflict():
    """No component agrees -> CONFLICT (a hard veto)."""
    assert compare_names("Greg Wexley", "Sarah Whitfield").level is Level.CONFLICT


def test_same_given_different_surname_is_weak_not_conflict():
    """Shared given, different surname -> WEAK (maiden/married/typo), never CONFLICT."""
    c = compare_names("Maria Schmidt", "Maria Fischer")
    assert c.level is Level.WEAK


def test_same_surname_different_given_is_moderate():
    """Same surname, different given (sibling?) -> MODERATE, surfaced not vetoed."""
    c = compare_names("Greg Wexley", "Priya Wexley")
    assert c.level is Level.MODERATE


def test_given_name_cut_short_is_a_prefix_not_a_different_name():
    """`Bart` / `Bartholomew` under one surname: surfaced for review, never read as a different person."""
    for short, whole in (("Bart Wexley", "Bartholomew Wexley"), ("Theo Wexley", "Theodore C. Wexley")):
        c = compare_names(short, whole)
        assert c.components["given"] == "prefix"
        assert c.level is Level.MODERATE
    assert compare_names("Al Wexley", "Alberta Wexley").components["given"] == "differ"


def test_missing_surname_one_side():
    """One mononym vs a full name: given exact -> MODERATE."""
    c = compare_names("Vladimir", "Vladimir Putin")
    assert c.level is Level.MODERATE


def test_surname_initial_compatible():
    """'Greg Wexley' vs 'Greg W': given exact + surname initial -> MODERATE, not differ/CONFLICT."""
    c = compare_names("Greg Wexley", "Greg W")
    assert c.components["surname"] == "initial"
    assert c.level is Level.MODERATE


def test_surname_initial_without_given_match_is_conflict():
    """'Hazel Pemberly' vs 'Greg W': a lone initial is not a surname match -> CONFLICT."""
    c = compare_names("Hazel Pemberly", "Greg W")
    assert c.level is Level.CONFLICT


@pytest.mark.parametrize(
    "written",
    ["Wexley Greg", "Wexley Greg - Seaview Regional Boys", "Wexley Greg (Finance)", "Greg Wexley (customer no. 5550)"],
)
def test_directory_style_names_match_the_person(written):
    """Surname-first without a comma, a ` - team` suffix or a bracketed note: still the same person."""
    assert compare_names(written, "Greg T. Wexley").level >= Level.STRONG


def test_swapped_order_is_strong_not_exact():
    c = compare_names("Wexley Greg", "Greg Wexley")
    assert c.level is Level.STRONG and c.components["order"] == "swapped"


def test_swapped_order_does_not_rescue_different_people():
    assert compare_names("Wexley Ruth", "Greg Wexley").level < Level.STRONG
    assert compare_names("Marta Quillon", "Greg Wexley").level is Level.CONFLICT
