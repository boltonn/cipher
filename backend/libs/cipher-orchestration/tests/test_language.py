import pytest

from cipher.orchestration.language import detect_language, detect_languages, reads_as_prose
from cipher.orchestration.settings import settings
from cipher.schemas.content.translation import LanguageDetector

needs_model = pytest.mark.skipif(
    settings.language_model_path is None or not settings.language_model_path.expanduser().is_file(),
    reason="no fastText language model",
)

FRENCH_NOTICE = (
    "Si l'embarquement vous est refusé, ou si votre vol est annulé ou retardé d'au moins deux heures, "
    "vous pourriez avoir droit à une indemnité."
)


@needs_model
def test_detects_a_french_notice():
    assert detect_language(FRENCH_NOTICE, detector=LanguageDetector.FASTTEXT) == "fr"


@needs_model
@pytest.mark.parametrize(
    "text",
    [
        "6054 ACS PETROLEUM RESEARCH FUND 6 5\n6055 1890 CAP BLDG-RETENTION IN MERCHAND 6 5\n6056 MUSIC TECHNOLOGY LAB",
        "Cc: Derek Hollenbeck; Pascal Delacroix; Yamini Subramanian; Reed Ashgrove",
        "Facebook, Inc. P.O. Box 10005, Palo Alto, CA 94303",
    ],
)
def test_lists_and_addresses_are_not_another_language(text: str):
    assert detect_language(text, detector=LanguageDetector.FASTTEXT) in ("en", None)


@needs_model
def test_a_table_of_arabic_names_and_numbers_is_arabic():
    table = "| أستراليا | 196 | 2 | 170 | 16 | 384 |\n| المانيا | 7 | 6 | 1 285 | 4 |\n| فرنسا | 12 | 3 | 44 |"
    assert detect_languages([table], detector=LanguageDetector.FASTTEXT) == ["ar"]


def test_lingua_still_available():
    pytest.importorskip("lingua")
    assert detect_language(FRENCH_NOTICE, detector=LanguageDetector.LINGUA) == "fr"


@pytest.mark.parametrize(
    ("text", "language", "expected"),
    [
        (FRENCH_NOTICE, "fr", True),
        ("Para obtener asistencia en español, llame al servicio de atención al cliente.", "es", True),
        ("Если посадка на рейс вам отказана, вы можете иметь право на компенсацию.", "ru", True),
        ("Executive Board: Jörg Brandt (Vorsitzender / Chairman), Uwe Kessler, Petra Lang", "de", False),
        ("Cc: Derek Hollenbeck; Pascal Delacroix; Yamini Subramanian; Reed Ashgrove", "cy", False),
        ("useEffect(() => { const token = localStorage.getItem('token'); if (token) {", "nl", False),
    ],
)
def test_prose_versus_lists_and_code(text: str, language: str, expected: bool):
    assert reads_as_prose(text, language) is expected
