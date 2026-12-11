import pytest

from cipher.schemas.content.email import EmailAddress


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("'Greg Wexley'", "Greg Wexley"),
        ('"priya wexley"', "priya wexley"),
        ("wexley213@yahoo.com", None),
        ("GWEXLEY04@GMAIL.COM", None),
        ("  ", None),
        (None, None),
        ("Greg Wexley (greg@x.com)", "Greg Wexley (greg@x.com)"),
        ("O'Brien", "O'Brien"),
    ],
)
def test_display_name_is_cleaned(raw, expected):
    assert EmailAddress(name=raw, value="greg@x.com").name == expected
