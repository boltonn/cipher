import pytest

from cipher.places.address import parse_address, same_address


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("12 Quillfield Rd\r\nDover, DE 19904\r\nSoc", "12 QUILLFIELD RD, DOVER, DE 19904"),
        ("12 Quillfield Ridge Road | Dover DE 19904-9560 | USA", "12 QUILLFIELD RIDGE RD, DOVER, DE 19904"),
        ("Address: 12 Quillfield Rd. | Dover | DE | 19904 | 302-555-0100", "12 QUILLFIELD RD, DOVER, DE 19904"),
        ("12 QUILLFIELD RO DOVER, DE 19944-1669", "12 QUILLFIELD RO, DOVER, DE 19944"),
        ("2311 Maplewood Dr Apt 403, Falls Church, VA 22043", "2311 MAPLEWOOD DR APT 403, FALLS CHURCH, VA 22043"),
        ("1521 Oakbridge Way 2202 Reston, VA 22182", "1521 OAKBRIDGE WAY 2202, RESTON, VA 22182"),
        ("P.O. Box 602, San Francisco, CA 94104-0602", "PO BOX 602, SAN FRANCISCO, CA 94104"),
    ],
)
def test_printed_forms_parse_to_one_shape(text: str, label: str):
    assert parse_address(text).label == label


@pytest.mark.parametrize("text", ["call me at 555 0100", "Quillfield Rd", "12 Quillfield Rd"])
def test_no_address_without_a_house_number_and_a_city_or_zip(text: str):
    assert parse_address(text) is None


def test_two_readings_of_one_address_are_the_same_place_and_neighbours_are_not():
    licence = parse_address("12 QUILLFIELD RO DOVER, DE 19944-1669")
    letter = parse_address("12 Quillfield Ridge Rd | Dover, DE 19904-9560")
    assert licence.key == letter.key and same_address(licence, letter)
    assert not same_address(letter, parse_address("14 Quillfield Ridge Rd | Dover, DE 19904"))
    assert not same_address(letter, parse_address("12 Harrow Ln | Dover, DE 19904"))
    assert not same_address(letter, parse_address("12 Quillfield Ridge Rd | Salem, OR 97301"))
