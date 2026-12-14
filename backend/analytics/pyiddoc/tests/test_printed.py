from pyiddoc.printed import parse_date, read_printed


def test_bilingual_captions_with_value_after_colon():
    lines = [
        "Primer apellido /Primercognom: Pactilla",  # OCR glued the second caption: the colon ends it
        "Nombre /Nom: Rufina, Loida",
        "Sexo/Sexe: F",
        "Nacionalidad/Nacionaltat: CICERANA",
    ]
    printed = read_printed(lines)
    assert printed.values == {
        "surname": "Pactilla",
        "given_names": "Rufina, Loida",
        "sex": "F",
        "nationality": "CICERANA",
    }


def test_two_fields_on_one_line():
    printed = read_printed(["Fecha de nacimiento /Datade nakement: 16.05.1960 Valido hasta /Valiis: 05.04.2026"])
    assert printed.dates == {"date_of_birth": "1960-05-16", "date_of_expiry": "2026-04-05"}


def test_value_on_next_line_and_english_decides_field():
    printed = read_printed(
        ["Nom / Surname", "JESUS", "Prénoms / Given names", "VERA BRUNA", "Passport No.", "FP3V8RY24"]
    )
    assert printed.values == {"surname": "JESUS", "given_names": "VERA BRUNA", "document_number": "FP3V8RY24"}


def test_next_line_that_is_a_caption_is_not_a_value():
    printed = read_printed(["Surname", "Given names", "ANNA"])
    assert printed.values == {"given_names": "ANNA"}


def test_mrz_lines_are_ignored():
    assert read_printed(["P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<"]).values == {}


def test_dates():
    assert parse_date("16 MAY/MAI 60") == "1960-05-16"
    assert parse_date("12 ДЕК 1984") == "1984-12-12"
    assert parse_date("2027-09-03") == "2027-09-03"
    assert parse_date("31.02.2020") is None
    assert parse_date("no date here") is None


def test_looks_like_document():
    """A title in any target language, or three captioned fields; ordinary prose is not a document."""
    from pyiddoc import document_titles, looks_like_document

    assert document_titles("ПАСПОРТ ГРАЖДАНИНА") == ["паспорт"]
    assert looks_like_document("UNITED STATES OF AMERICA\nPASSPORT")
    assert looks_like_document("Surname\nDOE\nGiven names\nJANE\nDate of birth\n01 JAN 1990")
    assert not looks_like_document("Thanks for the invoice, see you on Monday.")
    assert not looks_like_document("advisable to check the passportal settings")


def test_numeric_dates_follow_the_issuing_countrys_order():
    from pyiddoc import parse_date, printed_order

    assert parse_date("09/03/1961", month_first=True) == "1961-09-03"
    assert parse_date("09/03/1961") == "1961-03-09"
    assert parse_date("09 MAR 1961", month_first=True) == "1961-03-09"
    text = "DOB 09/03/1961 EXP 09/03/2029"
    assert printed_order("1961-03-09", text=text, month_first=True) == "1961-09-03"
    assert printed_order("1961-09-03", text=text, month_first=False) == "1961-03-09"
    assert printed_order("1961-03-09", text="no printed date", month_first=True) == "1961-03-09"
    assert printed_order("1961-03", text=text, month_first=True) == "1961-03"
