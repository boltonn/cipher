import pytest
from pyiddoc import DocumentType, MrzError, MrzFormat, Sex, check_digit, field_check_digit, find, parse
from pyiddoc.mrz import clean_line

# ICAO Doc 9303 specimens (fictional state UTO) and the French pre-2021 ID card example.
TD3 = ["P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<", "L898902C36UTO7408122F1204159ZE184226B<<<<<10"]
TD1 = ["I<UTOD231458907<<<<<<<<<<<<<<<", "7408122F1204159UTO<<<<<<<<<<<6", "ERIKSSON<<ANNA<MARIA<<<<<<<<<<"]
TD2 = ["I<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<", "D231458907UTO7408122F1204159<<<<<<<6"]
MRV_A = ["V<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<", "L8988901C4XXX4009078F96121096ZE184226B<<<<<<"]
MRV_B = ["V<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<", "L8988901C4XXX4009078F9612109<<<<<<<<"]
FRA_ID = ["IDFRADOUEL<<<<<<<<<<<<<<<<<<<<932013", "0506932020438CHRISTIANE<<NI2906209F3"]


def test_check_digit():
    assert check_digit("L898902C3") == "6"
    assert check_digit("740812") == "2"
    assert check_digit("<<<<<<<<<<<<<<") == "0"


@pytest.mark.parametrize(
    ("lines", "fmt", "doc_type", "number"),
    [
        (TD3, MrzFormat.TD3, DocumentType.PASSPORT, "L898902C3"),
        (TD1, MrzFormat.TD1, DocumentType.IDENTITY_CARD, "D23145890"),
        (TD2, MrzFormat.TD2, DocumentType.IDENTITY_CARD, "D23145890"),
        (MRV_A, MrzFormat.MRV_A, DocumentType.VISA, "L8988901C"),
        (MRV_B, MrzFormat.MRV_B, DocumentType.VISA, "L8988901C"),
        (FRA_ID, MrzFormat.FRA_ID, DocumentType.IDENTITY_CARD, "050693202043"),
    ],
)
def test_specimens_parse_with_every_check_passing(lines, fmt, doc_type, number):
    result = parse(lines)
    assert (result.format, result.document_type, result.document_number) == (fmt, doc_type, number)
    assert result.is_valid and not result.repairs


def test_td3_fields():
    result = parse(TD3)
    assert (result.surname, result.given_names) == ("ERIKSSON", "ANNA MARIA")
    assert result.date_of_birth.to_date().isoformat() == "1974-08-12"
    assert result.date_of_expiry.to_date().isoformat() == "2012-04-15"
    assert result.sex == Sex.FEMALE and result.nationality == "UTO"
    assert result.personal_number == "ZE184226B"
    assert [c.check for c in result.checks] == [
        "document_number",
        "date_of_birth",
        "date_of_expiry",
        "personal_number",
        "composite",
    ]


def test_failed_check_says_where():
    lines = [TD3[0], TD3[1][:13] + "740813" + TD3[1][19:]]  # birth date changed, check digit not
    result = parse(lines)
    failed = [c for c in result.checks if not c.is_valid]
    assert [c.check for c in failed] == ["date_of_birth", "composite"]
    birth = failed[0]
    assert (birth.line, birth.start, birth.end, birth.digit_position, birth.digit) == (2, 13, 19, 19, "2")


def test_letters_in_digit_positions_are_repaired():
    lines = [TD3[0], TD3[1].replace("7408122", "74O8I22")]
    result = parse(lines)
    assert result.is_valid
    assert [(r.line, r.position, r.read, r.repaired) for r in result.repairs] == [(2, 15, "O", "0"), (2, 17, "I", "1")]


def test_lookalike_in_document_number_repaired_only_when_checks_settle_it():
    lines = [TD3[0], "L8989O2C3" + TD3[1][9:]]  # 0 read as O
    result = parse(lines)
    assert result.document_number == "L898902C3" and result.is_valid
    assert [(r.position, r.read, r.repaired) for r in result.repairs] == [(5, "O", "0")]


def test_filler_misread_and_dropped_trailing_fillers():
    lines = ["P<UTOERIKSSON<<ANNA<MARIA<<K<<<<<<<", TD3[1]]  # K for `<`, trailing fillers lost
    result = parse(lines)
    assert (result.surname, result.given_names) == ("ERIKSSON", "ANNA MARIA")
    assert result.lines[0] == TD3[0]
    assert [(r.read, r.repaired) for r in result.repairs] == [("K", "<")]


def test_unknown_birth_day_stays_unknown():
    line = TD3[1][:13] + "7408<<" + check_digit("7408<<") + TD3[1][20:43]
    line += check_digit(line[0:10] + line[13:20] + line[21:43])
    result = parse([TD3[0], line])
    assert result.is_valid
    assert result.date_of_birth.precision == "month" and result.date_of_birth.to_date() is None


def test_germany_d_becomes_deu():
    result = parse(["P<D<<MUSTERMANN<<ERIKA<<<<<<<<<<<<<<<<<<<<<<", "C01X00T478D<<6408125F2702283<<<<<<<<<<<<<<<4"])
    assert result.issuing_country == "DEU" and result.nationality == "DEU"


def test_long_document_number_continues_in_optional_data():
    number = "D23145890123"
    line1 = ("I<UTO" + number[:9] + "<" + number[9:] + check_digit(number)).ljust(30, "<")
    line2 = "7408122F1204159UTO<<<<<<<<<<<"
    line2 += check_digit(line1[5:30] + line2[0:7] + line2[8:15] + line2[18:29])
    result = parse([line1, line2, TD1[2]])
    assert result.document_number == number and result.is_valid


def test_find_in_ocr_text():
    text = "PASSPORT\nSurname ERIKSSON\n" + TD3[0].replace("<", "« ", 3) + "\n" + TD3[1] + "\nfooter"
    (result,) = find(text)
    assert result.format == MrzFormat.TD3 and result.is_valid


def test_find_td1_and_td3_on_one_page():
    results = find("\n".join([*TD1, "some text", *TD3]))
    assert [r.format for r in results] == [MrzFormat.TD1, MrzFormat.TD3]


def test_find_two_lines_read_as_one():
    (result,) = find("Firma\n\n" + " ".join(TD2) + "\n")
    assert result.format == MrzFormat.TD2 and result.is_valid


def test_find_line_split_in_fragments_with_fillers_read_as_k():
    name_line = "P-UTOERIKSSON<<ANNA<MARIAKK"
    text = f"## {name_line}\n\n{'K' * 17}\n\n{TD3[1]}"
    (result,) = find(text)
    assert (result.surname, result.given_names) == ("ERIKSSON", "ANNA MARIA")
    assert result.lines[0] == TD3[0]


def test_every_filler_read_as_k():
    lines = [TD1[0], TD1[1], "ERIKSSONKKANNA<MARIAKKKKKKKKKK"]
    result = parse(lines)
    assert (result.surname, result.given_names) == ("ERIKSSON", "ANNA MARIA")


def test_names_ending_in_k_are_kept():
    for name in ("ERIK", "ERICK", "LEE"):
        line = f"SMITH<<{name}".ljust(30, "<")
        assert parse([TD1[0], TD1[1], line]).given_names == name


def test_not_an_mrz():
    assert find("Hello world\nnothing to see") == []
    with pytest.raises(MrzError):
        parse(["P<UTO<<<", "123"])


def test_find_in_markdown_with_escaped_fillers():
    text = "PASSPORT\n\n" + TD3[0].replace("<", "\\<") + "  \n" + TD3[1].replace("<", "\\<")
    (result,) = find(text)
    assert result.is_valid and result.given_names == "ANNA MARIA"


def test_clean_line():
    assert clean_line(" p<uto erik « ") == "P<UTOERIK<"


def test_country_code():
    """Codes, names in target languages and nationality words map to ICAO codes; unknown stays unknown."""
    from pyiddoc import country_code

    assert country_code("D") == "DEU"
    assert country_code("USA") == "USA"
    assert country_code("United States of America") == "USA"
    assert country_code("UNITED STATES") == "USA"
    assert country_code("Россия") == "RUS"
    assert country_code("American") == "USA"
    assert country_code("U.S.") == "USA"
    assert country_code("U.S.A.") == "USA"
    assert country_code("u.k.") == "GBR"
    assert country_code("XXA") == "XXA"
    assert country_code("Atlantis") is None
    assert country_code("ABC") is None


def test_field_check_digit_matches_the_specimen():
    assert field_check_digit("document_number", "l898 902c3") == "6"
    assert field_check_digit("date_of_birth", "1974-08-12") == "2"
    assert field_check_digit("date_of_expiry", "2012-04-15") == "9"
    assert field_check_digit("date_of_birth", "1974-13-12") is None
    assert field_check_digit("document_number", "L898-902") is None
