import pytest

from cipher.places.address import parse_address, same_address


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("12 Quillfield Rd\r\nThistlebury, DE 19998\r\nSoc", "12 QUILLFIELD RD, THISTLEBURY, DE 19998"),
        (
            "12 Quillfield Hollow Road | Thistlebury DE 19998-4417 | USA",
            "12 QUILLFIELD HOLLOW RD, THISTLEBURY, DE 19998",
        ),
        (
            "Address: 12 Quillfield Rd. | Thistlebury | DE | 19998 | 302-555-0100",
            "12 QUILLFIELD RD, THISTLEBURY, DE 19998",
        ),
        ("12 QUILLFIELD RO THISTLEBURY, DE 19948-1669", "12 QUILLFIELD RO, THISTLEBURY, DE 19948"),
        ("3407 Maplewood Dr Apt 403, Fennowick, VA 22999", "3407 MAPLEWOOD DR APT 403, FENNOWICK, VA 22999"),
        ("2860 Oakbridge Way 2202 Larkhaven, VA 22991", "2860 OAKBRIDGE WAY 2202, LARKHAVEN, VA 22991"),
        ("P.O. Box 602, San Francisco, CA 94104-0602", "PO BOX 602, SAN FRANCISCO, CA 94104"),
    ],
)
def test_printed_forms_parse_to_one_shape(text: str, label: str):
    assert parse_address(text).label == label


@pytest.mark.parametrize("text", ["call me at 555 0100", "Quillfield Rd", "12 Quillfield Rd"])
def test_no_address_without_a_house_number_and_a_city_or_zip(text: str):
    assert parse_address(text) is None


def test_two_readings_of_one_address_are_the_same_place_and_neighbours_are_not():
    licence = parse_address("12 QUILLFIELD RO THISTLEBURY, DE 19948-1669")
    letter = parse_address("12 Quillfield Hollow Rd | Thistlebury, DE 19998-4417")
    assert licence.key == letter.key and same_address(licence, letter)
    assert not same_address(letter, parse_address("14 Quillfield Hollow Rd | Thistlebury, DE 19998"))
    assert not same_address(letter, parse_address("12 Harrow Ln | Thistlebury, DE 19998"))
    assert not same_address(letter, parse_address("12 Quillfield Hollow Rd | Salem, OR 97301"))


@pytest.mark.parametrize(
    ("text", "label", "country"),
    [
        ("125075, Москва, Лесная ул., д. 5", "ЛЕСНАЯ 5, МОСКВА, 125075", None),
        ("ул. Лесная, д. 5 корп. 2, кв. 17, г. Москва, Московская обл.", "ЛЕСНАЯ 5 17, МОСКВА", "RU"),
        ("ul. Lesnaya d. 5, kv.176, g. MOSKVA, 125075", "5 LESNAYA 176, MOSKVA, 125075", None),
        ("01033, м. Київ, вул. Садова, 60", "САДОВА 60, КИЇВ, 01033", "UA"),
        ("ж.к. Белите брези, бл. 104, вх. 1, ет. 2, ап. 4, 1680 София", "БЕЛИТЕ БРЕЗИ 104 4, СОФИЯ, 1680", "BG"),
        ("бул. „Гоце Делчев“ бр. 9, 1000 Скопје", "ГОЦЕ ДЕЛЧЕВ 9, СКОПЈЕ, 1000", "MK"),
        (
            "تهران، خیابان گلبرگ غربی، کوچه نسترن، پلاک ۱۴، واحد ۷ - کد پستی: ۱۹۹۴۸-۳۷۶۵۱",
            "گلبرگ غربی 14 7, 1994837651",
            "IR",
        ),
        ("الرياض - حي العليا - شارع الأمير سلطان - مبنى ٤٤٨٢ - الرمز البريدي ١٢٢١٤", "الأمير سلطان 4482, 12214", None),
        ("ص.ب ٣٤٥٦ جدة ٢١٤٧١", "PO BOX 3456, 21471", None),
        ("广东省深圳市南山区科发路28号3号楼2单元501室", "科发路 28 501, 深圳市", "CN"),
    ],
)
def test_world_printed_forms(text: str, label: str, country: str | None):
    parsed = parse_address(text)
    assert (parsed.label, parsed.country) == (label, country)


def test_two_readings_of_one_world_address_are_the_same_place():
    footer = parse_address("125075, г. Москва, ул. Лесная, д. 5")
    letter = parse_address("Лесная ул., д.5, г. Москва")
    assert same_address(footer, letter)
    assert not same_address(footer, parse_address("125075, г. Москва, ул. Лесная, д. 7"))
    assert parse_address("Persian digits ۱۲ and Arabic ١٢") is None
