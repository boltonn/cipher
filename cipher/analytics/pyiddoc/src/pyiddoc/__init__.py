"""Identity documents: machine-readable zones (checks, repairs, national rules) and printed fields."""

from pyiddoc.countries import country_code
from pyiddoc.mrz import MrzError, check_digit, find, parse
from pyiddoc.printed import PrintedFields, parse_date, read_printed
from pyiddoc.schemas import DocumentType, MrzCheck, MrzFormat, MrzRepair, MrzResult, PartialDate, Sex
from pyiddoc.words import document_titles, looks_like_document

__all__ = [
    "DocumentType",
    "MrzCheck",
    "MrzError",
    "MrzFormat",
    "MrzRepair",
    "MrzResult",
    "PartialDate",
    "PrintedFields",
    "Sex",
    "check_digit",
    "country_code",
    "document_titles",
    "find",
    "looks_like_document",
    "parse",
    "parse_date",
    "read_printed",
]
