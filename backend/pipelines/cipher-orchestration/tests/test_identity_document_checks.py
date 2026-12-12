from datetime import date

from cipher.orchestration.identity_document_checks import check_mrz
from cipher.schemas.identity.identity_document import DocumentFieldName, IdentityDocumentFields

SPECIMEN = "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\nL898902C36UTO7408122F1204159ZE184226B<<<<<10"


def test_specimen_passes_and_states_its_values() -> None:
    checked = check_mrz(SPECIMEN)
    assert checked.is_mrz_valid and checked.error is None
    assert checked.values[DocumentFieldName.DOCUMENT_NUMBER] == "L898902C3"
    assert checked.values[DocumentFieldName.DATE_OF_BIRTH] == "1974-08-12"
    assert checked.values[DocumentFieldName.SURNAME_MRZ] == "ERIKSSON"


def test_a_wrong_digit_fails_its_check() -> None:
    checked = check_mrz(SPECIMEN.replace("7408122", "7408132"))
    assert checked.is_mrz_valid is False
    assert {c.check for c in checked.mrz_checks if not c.is_valid} >= {"date_of_birth"}


def test_fields_are_tested_against_printed_check_digits() -> None:
    fields = IdentityDocumentFields(document_number="L898902C3", date_of_birth=date(1974, 8, 13))
    checks = check_mrz(SPECIMEN, fields=fields).field_checks
    assert checks[DocumentFieldName.DOCUMENT_NUMBER].is_valid
    assert not checks[DocumentFieldName.DATE_OF_BIRTH].is_valid
    assert checks[DocumentFieldName.DATE_OF_BIRTH].digit == "2"


def test_unreadable_and_empty_text() -> None:
    assert check_mrz("hello").error
    assert check_mrz("  \n").mrz is None


def test_a_field_reading_the_mrz_keeps_fillers_inside_a_number() -> None:
    lines = "P<UTOWEXLEY<<THOMAS<<<<<<<<<<<<<<<<<<<<<<<<<\nL898902C36UTO7408122M1204159123456<789<<<<72"
    zone = check_mrz(lines)
    stated = zone.values[DocumentFieldName.PERSONAL_NUMBER]
    printed = next(c for c in zone.mrz_checks if c.check == "personal_number")
    fields = IdentityDocumentFields(personal_number=stated)
    assert stated == "123456789" and printed.is_valid
    assert check_mrz(lines, fields=fields).field_checks[DocumentFieldName.PERSONAL_NUMBER].is_valid


def test_values_are_offered_only_when_their_check_passes() -> None:
    values = check_mrz(SPECIMEN.replace("7408122", "7408132")).values
    assert DocumentFieldName.DATE_OF_BIRTH not in values
    assert DocumentFieldName.NATIONALITY not in values
    assert values[DocumentFieldName.DOCUMENT_NUMBER] == "L898902C3"
