"""Fields of the printed (visual) zone from OCR lines, by caption: no model.

Identity documents caption each field, usually in the issuing language and English
("Nom / Surname"). A line that holds a caption gives its value after the caption on the same line,
or else on the next line that is not itself a caption. Captions are the ones real documents print
(ICAO 9303 part 4-7 visual zone headings and their national translations), longest match first;
when a line has several, an English one decides the field, since "Nom" is a surname in French and a
given name in Catalan.
"""

import re
import unicodedata
from datetime import date

from pydantic import BaseModel, Field

CAPTIONS: dict[str, tuple[str, ...]] = {
    "surname": (
        "surname",
        "surnames",
        "family name",
        "last name",
        "primary identifier",
        "nom de famille",
        "nom",
        "apellidos",
        "apellido",
        "primer apellido",
        "cognome",
        "cognoms",
        "primer cognom",
        "familienname",
        "achternaam",
        "apelido",
        "apelidos",
        "фамилия",
        "прізвище",
        "姓",
        "nazwisko",
        "příjmení",
    ),
    "given_names": (
        "given names",
        "given name",
        "forenames",
        "first name",
        "first names",
        "secondary identifier",
        "prénoms",
        "prénom",
        "nombre",
        "nombres",
        "nome",
        "nomi",
        "vornamen",
        "vorname",
        "voornamen",
        "nom propi",
        "имя",
        "ім'я",
        "名",
        "imiona",
        "jméno",
    ),
    "date_of_birth": (
        "date of birth",
        "birth date",
        "date de naissance",
        "fecha de nacimiento",
        "data di nascita",
        "geburtsdatum",
        "geboortedatum",
        "data de nascimento",
        "data de naixement",
        "дата рождения",
        "дата народження",
        "出生日期",
        "data urodzenia",
        "datum narození",
    ),
    "place_of_birth": (
        "place of birth",
        "birth place",
        "lieu de naissance",
        "lugar de nacimiento",
        "luogo di nascita",
        "geburtsort",
        "geboorteplaats",
        "local de nascimento",
        "lloc de naixement",
        "место рождения",
        "місце народження",
        "出生地点",
        "miejsce urodzenia",
        "místo narození",
    ),
    "sex": (
        "sex",
        "gender",
        "sexe",
        "sexo",
        "sesso",
        "geschlecht",
        "geslacht",
        "пол",
        "стать",
        "性别",
        "płeć",
        "pohlaví",
    ),
    "nationality": (
        "nationality",
        "nationalité",
        "nacionalidad",
        "nazionalità",
        "cittadinanza",
        "staatsangehörigkeit",
        "nationaliteit",
        "nacionalidade",
        "nacionalitat",
        "гражданство",
        "громадянство",
        "国籍",
        "obywatelstwo",
        "státní občanství",
    ),
    "date_of_issue": (
        "date of issue",
        "issue date",
        "date issued",
        "date de délivrance",
        "fecha de expedición",
        "fecha de emisión",
        "data di rilascio",
        "ausstellungsdatum",
        "datum van afgifte",
        "data de emissão",
        "data d'expedició",
        "дата выдачи",
        "дата видачі",
        "签发日期",
        "data wydania",
        "datum vydání",
    ),
    "date_of_expiry": (
        "date of expiry",
        "expiry date",
        "expiry",
        "expires",
        "valid until",
        "date d'expiration",
        "valable jusqu'au",
        "fecha de caducidad",
        "válido hasta",
        "valido hasta",
        "data di scadenza",
        "scadenza",
        "gültig bis",
        "geldig tot",
        "vervaldatum",
        "válido até",
        "data de validade",
        "vàlid fins",
        "valid fins",
        "действителен до",
        "дійсний до",
        "有效期至",
        "data ważności",
        "platnost do",
    ),
    "document_number": (
        "passport no",
        "passport number",
        "document no",
        "document number",
        "card no",
        "card number",
        "no du passeport",
        "n° du passeport",
        "numéro du document",
        "numéro",
        "número de pasaporte",
        "número de documento",
        "núm. de soporte",
        "num soporte",
        "número",
        "passaporto n",
        "numero documento",
        "num",
        "n°",
        "pass-nr",
        "ausweisnummer",
        "documentnummer",
        "paspoortnummer",
        "número do passaporte",
        "nº",
        "номер",
        "номер паспорта",
        "护照号",
        "numer dokumentu",
        "číslo dokladu",
    ),
    "personal_number": (
        "personal no",
        "personal number",
        "personal no.",
        "national number",
        "national identity number",
        "no personnel",
        "numéro personnel",
        "dni",
        "codice fiscale",
        "persoonsnummer",
        "bsn",
        "n.º de identificação",
        "número de identificação",
        "личный номер",
        "pesel",
        "rodné číslo",
    ),
    "issuing_authority": (
        "authority",
        "issuing authority",
        "issued by",
        "autorité",
        "autorité de délivrance",
        "autoridad",
        "autorità",
        "behörde",
        "ausstellende behörde",
        "afgegeven door",
        "autoridade",
        "autoritat",
        "орган, выдавший",
        "орган що видав",
        "签发机关",
        "organ wydający",
        "úřad",
    ),
    "address": (
        "address",
        "domicile",
        "adresse",
        "domicilio",
        "dirección",
        "indirizzo",
        "residenza",
        "anschrift",
        "wohnort",
        "adres",
        "woonplaats",
        "morada",
        "endereço",
        "domicili",
        "адрес",
        "адреса",
        "住址",
        "adres zamieszkania",
        "bydliště",
    ),
}

# English captions decide the field when a line is bilingual ("Nom / Surname").
_ENGLISH = {
    "surname",
    "surnames",
    "family name",
    "last name",
    "primary identifier",
    "given names",
    "given name",
    "forenames",
    "first name",
    "first names",
    "secondary identifier",
    "date of birth",
    "birth date",
    "place of birth",
    "birth place",
    "sex",
    "gender",
    "nationality",
    "date of issue",
    "issue date",
    "date issued",
    "date of expiry",
    "expiry date",
    "expiry",
    "expires",
    "valid until",
    "passport no",
    "passport number",
    "document no",
    "document number",
    "card no",
    "card number",
    "personal no",
    "personal number",
    "personal no.",
    "national number",
    "national identity number",
    "authority",
    "issuing authority",
    "issued by",
    "address",
}

_MONTHS = {
    month: number
    for number, names in enumerate(
        (
            ("jan", "janv", "ene", "gen", "jän", "янв", "січ"),
            ("feb", "fév", "fev", "febr", "фев", "лют"),
            ("mar", "mars", "mär", "maa", "мар", "бер"),
            ("apr", "avr", "abr", "кві", "апр"),
            ("may", "mai", "mayo", "mag", "mei", "maio", "май", "тра"),
            ("jun", "juin", "giu", "jun", "июн", "чер"),
            ("jul", "juil", "lug", "июл", "лип"),
            ("aug", "août", "ago", "agt", "авг", "сер"),
            ("sep", "sept", "set", "сен", "вер"),
            ("oct", "okt", "out", "ott", "окт", "жов"),
            ("nov", "ноя", "лис"),
            ("dec", "déc", "dic", "dez", "des", "дек", "гру"),
        ),
        start=1,
    )
    for month in names
}
_DATE = re.compile(r"\b(\d{1,2})\s*[./\- ]\s*(\d{1,2}|[^\W\d_]{3,5})(?:/[^\W\d_]{3,5})?\.?\s*[./\- ]\s*(\d{4}|\d{2})\b")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_NUMBER = re.compile(r"\b(?=[A-Z0-9 ]*\d)[A-Z0-9]{2,}(?: ?[A-Z0-9]{2,}){0,3}\b")


class PrintedFields(BaseModel):
    """Values read from the printed zone, as printed (dates also as ISO when they parse)."""

    values: dict[str, str] = Field(default_factory=dict)
    dates: dict[str, str] = Field(default_factory=dict, description="ISO dates for the date_* fields")


_CAPTION_PATTERNS = sorted(
    (
        (
            caption.split()[0],
            re.compile(r"(?<!\w)" + r"\W*".join(re.escape(word) for word in caption.split()) + r"(?!\w)"),
            caption,
            field,
        )
        for field, captions in CAPTIONS.items()
        for caption in captions
    ),
    key=lambda entry: -len(entry[2]),
)
_SEPARATORS = re.compile(r"^\s*[/|]\s*$")  # "Nom / Surname"; a bare space separates two fields


def _caption_groups(line: str) -> list[tuple[int, int, str]]:
    """`(start, end, field)` per caption on the line, in order.

    Captions joined by a slash ("Nom / Surname") are one caption; an English one decides
    its field, else the first.
    """
    lowered = line.lower()
    taken: list[tuple[int, int, str, str]] = []
    for first_word, pattern, caption, field in _CAPTION_PATTERNS:
        if first_word not in lowered:  # far quicker than the pattern, and most captions are on no line
            continue
        for match in pattern.finditer(lowered):
            if all(match.end() <= start or match.start() >= end for start, end, _, _ in taken):
                taken.append((match.start(), match.end(), caption, field))
    taken.sort()
    groups: list[list[tuple[int, int, str, str]]] = []
    for entry in taken:
        if groups and _SEPARATORS.match(line[groups[-1][-1][1] : entry[0]]):
            groups[-1].append(entry)
        else:
            groups.append([entry])
    result = []
    for group in groups:
        english = [field for _, _, caption, field in group if caption in _ENGLISH]
        result.append((group[0][0], group[-1][1], english[0] if english else group[0][3]))
    return result


def _clean_value(text: str) -> str:
    """Text after a caption: an untranslated second caption ends with a colon, so keep what follows it."""
    if ":" in text:
        text = text.rsplit(":", 1)[1]
    return text.strip(" /:|-.,").strip()


MONTH_FIRST_COUNTRIES = frozenset({"USA", "FSM", "MHL", "PLW", "PHL"})


def parse_date(text: str, *, month_first: bool = False) -> str | None:
    """`16.05.1960`, `16 MAY/MAI 60`, `16 мая 1960` or ISO → ISO; None when it doesn't parse.

    Args:
        text: The printed date.
        month_first: Numeric dates put the month first (United States documents).
    """
    if match := _ISO_DATE.search(text):
        year, month, day = (int(g) for g in match.groups())
    elif match := _DATE.search(text):
        day_text, month_text, year_text = match.groups()
        if month_first and month_text.isdigit():
            day_text, month_text = month_text, day_text
        month = int(month_text) if month_text.isdigit() else _MONTHS.get(month_text.casefold()[:4].rstrip("."))
        if month is None:
            month = _MONTHS.get(month_text.casefold()[:3])
        day, year = int(day_text), int(year_text)
        if year < 100:
            year += 1900 if year > date.today().year % 100 + 10 else 2000
    else:
        return None
    try:
        return date(year, month, day).isoformat() if month else None
    except ValueError:
        return None


def printed_order(value: str, *, text: str, month_first: bool) -> str:
    """A model's ISO date, with day and month swapped when the printed text reads that way.

    A numeric date in `text` whose digits match `value` in either order is read in the
    issuing country's order; `value` comes back unchanged when no printed date matches.

    Args:
        value: The ISO date (YYYY-MM-DD) the model gave.
        text: OCR text of the same page.
        month_first: The issuing country prints the month first.
    """
    if len(value) != 10:
        return value
    year, month, day = value.split("-")
    for match in _DATE.finditer(text):
        first, second, printed_year = match.groups()
        if not second.isdigit() or not printed_year.endswith(year[-len(printed_year) :]):
            continue
        if {int(first), int(second)} != {int(month), int(day)}:
            continue
        parsed = parse_date(match.group(), month_first=month_first)
        if parsed and parsed[:4] == year:
            return parsed
    return value


def _typed(field: str, value: str) -> str | None:
    if not value:
        return None
    if field.startswith("date_"):
        return value if parse_date(value) else None
    if field == "sex":
        letter = re.search(r"\b([MFX])\b", value.upper())
        return letter.group(1) if letter else None
    if field in ("document_number", "personal_number"):
        number = _NUMBER.search(value.upper())
        return number.group() if number else None
    return value


def read_printed(lines: list[str]) -> PrintedFields:
    """Caption → value for each field found in OCR lines (in reading order); the first value wins."""
    cleaned = [unicodedata.normalize("NFKC", line).strip() for line in lines]
    cleaned = [line for line in cleaned if line and "<<" not in line]
    groups = [_caption_groups(line) for line in cleaned]
    result = PrintedFields()
    for index, (line, line_groups) in enumerate(zip(cleaned, groups, strict=True)):
        for position, (_, end, field) in enumerate(line_groups):
            if field in result.values:
                continue
            next_start = line_groups[position + 1][0] if position + 1 < len(line_groups) else len(line)
            value = _typed(field, _clean_value(line[end:next_start]))
            is_last = position == len(line_groups) - 1
            if value is None and is_last and index + 1 < len(cleaned) and not groups[index + 1]:
                value = _typed(field, _clean_value(cleaned[index + 1]))
            if value is None:
                continue
            result.values[field] = value
            if field.startswith("date_") and (iso := parse_date(value)):
                result.dates[field] = iso
    return result
