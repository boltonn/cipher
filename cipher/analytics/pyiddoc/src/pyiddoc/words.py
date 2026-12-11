"""Whether OCR text reads like an identity document: a document title, or captions for several fields.

Used to pick candidates cheaply before a model looks at the image. Titles are what documents print
as their heading, in the languages CIPHER targets; captions come from `printed.CAPTIONS`.
"""

import re

from pyiddoc.printed import read_printed

TITLES: tuple[str, ...] = (
    # passports and travel documents
    "passport",
    "passeport",
    "pasaporte",
    "passaporto",
    "reisepass",
    "паспорт",
    "паспорт громадянина",
    "护照",
    "護照",
    "گذرنامه",
    "جواز سفر",
    "travel document",
    "titre de voyage",
    # identity cards
    "identity card",
    "national identity card",
    "carte nationale d'identité",
    "carte d'identité",
    "documento nacional de identidad",
    "personalausweis",
    "удостоверение личности",
    "посвідчення особи",
    "居民身份证",
    "身份证",
    "کارت ملی",
    "بطاقة الهوية",
    # residence permits
    "residence permit",
    "permanent resident",
    "titre de séjour",
    "permiso de residencia",
    "aufenthaltstitel",
    "вид на жительство",
    "посвідка на проживання",
    # visas
    "visa",
    "виза",
    "віза",
    "签证",
    "ویزا",
    "تأشيرة",
    # driving licences
    "driver license",
    "driver's license",
    "drivers license",
    "driving licence",
    "permis de conduire",
    "permiso de conducción",
    "licencia de conducir",
    "führerschein",
    "водительское удостоверение",
    "посвідчення водія",
    "驾驶证",
    "گواهینامه رانندگی",
)
MIN_CAPTIONED_FIELDS = 3

_TITLE_RE = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(t) for t in sorted(TITLES, key=len, reverse=True)) + r")(?!\w)"
)


def document_titles(text: str) -> list[str]:
    """Document titles in `text` (case-folded), in order of appearance."""
    return _TITLE_RE.findall(text.casefold())


def looks_like_document(text: str) -> bool:
    """A document title, or captions for at least `MIN_CAPTIONED_FIELDS` distinct fields."""
    if document_titles(text):
        return True
    return len(read_printed(text.splitlines()).values) >= MIN_CAPTIONED_FIELDS
