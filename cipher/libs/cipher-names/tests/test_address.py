import pytest

from cipher.names.address import AddressAgreement, address_name_agreement, is_role_address

MATCH, CONFLICT, NEUTRAL = AddressAgreement.MATCH, AddressAgreement.CONFLICT, AddressAgreement.NEUTRAL


@pytest.mark.parametrize(
    ("address", "names", "expected"),
    [
        ("gwexley04@gmail.com", ["Greg W"], MATCH),
        ("gwexley04@gmail.com", ["Greg Wexley"], MATCH),
        ("gwexley04@gmail.com", ["Theodore Wexley"], CONFLICT),
        ("tfwexley@hotmail.com", ["T F Wexley"], MATCH),
        ("tfwexley@hotmail.com", ["Theodore Wexley"], MATCH),
        ("tfwexley@hotmail.com", ["Priya Wexley"], CONFLICT),
        ("mail@tfwexley.net", ["Ted Wexley"], MATCH),
        ("mail@tfwexley.net", ["Priya Wexley"], CONFLICT),
        ("greg.wexley@coastalsoccerclub.com", ["Greg W"], MATCH),
        ("wexley213@yahoo.com", ["Greg W"], NEUTRAL),
        ("wexley213@yahoo.com", ["Theodore Wexley"], NEUTRAL),
        ("service@wayfair.com", ["Priya Wexley"], NEUTRAL),
        ("info@cvent.com", ["Greg Wexley"], NEUTRAL),
    ],
)
def test_address_name_agreement(address: str, names: list[str], expected: AddressAgreement):
    """An address agrees with, contradicts, or says nothing about each name."""
    assert address_name_agreement(address, names) == expected


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("info@cvent.com", True),
        ("noreply@github.com", True),
        ("no-reply+abc@accounts.google.com", True),
        ("do_not_reply@bank.com", True),
        ("notifications-123@facebookmail.com", True),
        ("gwexley04@gmail.com", False),
        ("mail@tfwexley.net", False),
        ("information.officer@acme.com", False),
    ],
)
def test_is_role_address(address: str, expected: bool):
    """Shared/automated mailboxes are recognised by their local part."""
    assert is_role_address(address) is expected
