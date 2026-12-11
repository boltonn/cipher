"""National rules on top of ICAO 9303: one entry per issuing country (or document code).

A rule may rename codes, read national fields out of optional data, decode a national name alphabet,
and add checks. Every rule names its source; rules not yet confirmed on a real document say so in
`is_verified`, and results carry the rule name so they can be found again if it changes.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from pyiddoc.schemas import MrzFormat, MrzResult

# Codes that are not ISO 3166 alpha-3 but that ICAO 9303 part 3 allows.
ICAO_EXTRA_CODES = {
    "D": "DEU",  # Germany writes D<< in the MRZ
    "UNO": "UNO",  # United Nations official
    "UNA": "UNA",  # UN specialized agency
    "UNK": "UNK",  # Kosovo (UNMIK)
    "XXA": "XXA",  # stateless person
    "XXB": "XXB",  # refugee (1951 convention)
    "XXC": "XXC",  # refugee (other)
    "XXX": "XXX",  # unspecified nationality
    "EUE": "EUE",  # European Union
}


def normalize_country(code: str) -> str:
    """`D<<` → `DEU`; fillers dropped."""
    stripped = code.replace("<", "")
    return ICAO_EXTRA_CODES.get(stripped, stripped)


# Printed forms and nationality words the Natural Earth names (data/country_names.json) lack.
_PRINTED_FORMS = {
    "usa": "USA",
    "u.s.a.": "USA",
    "u.s.": "USA",
    "us": "USA",
    "american": "USA",
    "united states of america usa": "USA",
    "great britain": "GBR",
    "uk": "GBR",
    "british": "GBR",
    "british citizen": "GBR",
    "russian": "RUS",
    "российская федерация": "RUS",
    "рф": "RUS",
    "ukrainian": "UKR",
    "україна": "UKR",
    "china": "CHN",
    "中国": "CHN",
    "chinese": "CHN",
    "iranian": "IRN",
    "iran (islamic republic of)": "IRN",
    "french": "FRA",
    "française": "FRA",
    "français": "FRA",
    "spanish": "ESP",
    "española": "ESP",
    "español": "ESP",
    "german": "DEU",
    "deutsch": "DEU",
    "saudi": "SAU",
    "saudi arabian": "SAU",
    "korea": "KOR",
    "türkiye": "TUR",
    "viet nam": "VNM",
}


@cache
def _country_names() -> dict[str, str]:
    return json.loads((Path(__file__).parent / "data" / "country_names.json").read_text())


def country_code(value: str | None) -> str | None:
    """A country as printed (code, name in a target language, or nationality word) → its ICAO code; None if unknown.

    `D` → `DEU`, `United States of America` → `USA`, `Россия` → `RUS`, `American` → `USA`. Unknown
    values return None rather than a guess.
    """
    if not value or not value.strip():
        return None
    text = " ".join(value.replace("<", " ").split())
    if text.isascii() and text.isalpha() and text.isupper() and len(text) <= 3:
        code = normalize_country(text)
        if code in ICAO_EXTRA_CODES.values() or code in _country_names().values():
            return code
    key = text.casefold().strip(" .,")
    return _PRINTED_FORMS.get(key) or _country_names().get(key)


# Russian internal passport (ПАСПОРТ РФ, document code PN): the name is written one letter per Cyrillic
# letter, digits standing in for letters Latin cannot spell, and the optional data holds the last digit
# of the series and number, the date of issue and the issuing department code.
_RUS_ALPHABET = dict(
    zip(
        "ABVGDE2JZIQKLMNOPRSTUFHC34WXY9678",
        "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ",
        strict=True,
    )
)


def _rus_internal(result: MrzResult) -> MrzResult:
    optional = result.lines[1][28:42]
    details = {
        "surname_native": "".join(_RUS_ALPHABET.get(c, c) for c in result.surname.replace(" ", "")),
        "given_names_native": " ".join(
            "".join(_RUS_ALPHABET.get(c, c) for c in part) for part in result.given_names.split()
        ),
    }
    if optional[:1].isdigit():
        details["date_of_issue"] = optional[1:7]
        details["department_code"] = optional[7:13]
        result.document_number = result.document_number[:3] + optional[0] + result.document_number[3:]
    return result.model_copy(update={"details": details, "country_rule": "rus_internal_passport"})


@dataclass(frozen=True)
class CountryRule:
    name: str
    applies: Callable[[MrzResult], bool]
    apply: Callable[[MrzResult], MrzResult]
    source: str
    is_verified: bool


RULES: tuple[CountryRule, ...] = (
    CountryRule(
        name="rus_internal_passport",
        applies=lambda r: r.format == MrzFormat.TD3 and r.document_code == "PN" and r.issuing_country == "RUS",
        apply=_rus_internal,
        source="Russian internal passport MRZ (MVD order 851, 2017); letter table and optional-data layout",
        is_verified=False,
    ),
)


def apply_rules(result: MrzResult) -> MrzResult:
    """Apply the first national rule that matches."""
    for rule in RULES:
        if rule.applies(result):
            return rule.apply(result)
    return result
