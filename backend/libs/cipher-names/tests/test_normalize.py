"""String folding."""

import pytest

from cipher.names.normalize import fold, is_full_name, tokens


def test_diacritics_stripped_latin():
    """Latin diacritics are removed."""
    assert fold("José García Hernández") == "jose garcia hernandez"


def test_case_and_whitespace():
    """Casefold and whitespace collapse."""
    assert fold("  Greg   WEXLEY ") == "greg wexley"


def test_non_latin_scripts_pass_through():
    """Cyrillic is not transliterated by fold()."""
    assert fold("Владимир") == "владимир"


def test_format_characters_removed():
    """Zero-width and bidi-control characters are dropped."""
    assert fold("Greg​Wexley‎") == "gregwexley"


def test_nfkc_ligatures_and_fullwidth():
    """Compatibility forms are normalized."""
    assert fold("ﬁnn") == "finn"
    assert fold("ＧＲＥＧ") == "greg"


def test_tokens_split_on_punctuation():
    """Tokenizer breaks on commas, dots, hyphens, apostrophes."""
    assert tokens("Wexley, Greg R.") == ["wexley", "greg", "r"]
    assert tokens("Anne-Marie O'Brien") == ["anne", "marie", "o", "brien"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [("Greg Wexley", True), ("Wexley, Greg", True), ("G Wexley", False), ("G. Wexley", False), ("Greg", False)],
)
def test_is_full_name(name: str, expected: bool) -> None:
    assert is_full_name(name) is expected
