"""Street addresses outside the US: the printed forms of the countries in nerd's address research.

Marker-based and offline: each country writes a house, flat, street, city and PO box with its own words
(`д.` / `буд.` / `бр.` / `پلاک` / `号`, `кв.` / `ап.` / `واحد` / `室`, `ул.` / `вул.` / `خیابان` / `شارع` / `路`) and its own
postcode shape. A part is read after (or, in Chinese, before) its marker, so the order the parts come in
-- postcode first or last, Chinese large-to-small, Persian route chains -- doesn't matter.
Formats: `backend/analytics/nerd/address-formats.md`.
"""

import re
import unicodedata

# Persian and Arabic-Indic digits; full-width forms go through NFKC
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_TATWEEL_ZWNJ = re.compile("[ـ‌‏‎]")
_NUM = r"(\d{1,6}(?:\s?[/-]\s?\d{1,4})?(?:\s?[A-Za-zА-Яа-яЁёІіЇїЄєҐґ]\b)?)"
_SEP = r"[\s.:№#]*"

_PO_BOX = re.compile(
    r"(?:\b[аa]\s?/\s?[яс]|\bп\.\s?к\.|\bP\.?\s?O\.?\s?B(?:OX|ox)|\bPOB\b|\bPP\b|\bП\.\s?фах|ص\s?\.\s?ب|صندوق\s?(?:بريد|پستی)|ص\s?\.\s?پ)"
    + _SEP
    + r"(\d{1,7}(?:-\d{1,6})?)",
    re.IGNORECASE,
)
_HOUSE = re.compile(
    r"(?:(?<![\w])(?:д|дом|буд|будинок|бр|бл|dom|d|br|bl|No|NO|Nr|nr)\b|№|پلاک|\bپ\.|مبنى|عمارة|بناية|بناء|دار|رقم المبنى|Bldg)"
    + _SEP
    + _NUM,
)
_HOUSE_ZH = re.compile(r"(\d{1,5}(?:-\d{1,4})?)号")
_UNIT = re.compile(
    r"(?:(?<![\w])(?:кв|квартира|оф|офис|ап|пом|прим|kv|of|ap|stan|Apt|Unit|Office|Flat|Room|Rm)\b|واحد|شقة|مكتب)"
    + _SEP
    + r"(\d{1,5}[A-Za-zА-Яа-я]?)",
)
_UNIT_ZH = re.compile(r"(\d{1,5})(?:室|房)")
_STREET_MARK = (
    r"ул|улица|вул|вулиця|бул|бульв|б-р|пр-т|пр-кт|просп|проспект|пер|пров|наб|пл|ш|шоссе|проезд|туп|мкр|"
    r"ж\.\s?к|жк|ul|vul|bul|pr|per|ulitsa|prospekt|көшесі|даңғылы"
)
_STREET_BEFORE = re.compile(
    rf"(?<![\w])(?:{_STREET_MARK})\b\.?\s*([„“\x22«]?[^\W\d_][^,،\n|]*?)(?=\s*(?:[,،\n|]|\s(?:д|дом|буд|бр|d|dom|br|№)\b|\s\d|$))"
)
_STREET_AFTER = re.compile(
    r"([^\s,،\n|][^,،\n|]*?)\s+(?:ул|вул|пер|пр-т|просп|б-р|ш|трг|trg)\.?(?=\s*(?:[,،\n|]|\s(?:бр|br|д|дом|№)\b|\s\d|$))"
)
_STREET_FA_AR = re.compile(r"(?:خیابان|خ\.|شارع|ش\s|کوچه|طريق|بلوار)\s*([^,،\n|\-]+?)(?=\s*(?:[,،\n|\-]|$))")
_STREET_ZH = re.compile(r"([一-鿿]{1,12}?(?:路|街|大道|巷|弄|胡同))")
_CITY = re.compile(
    r"(?<![\w])(?:г|м|гр|город|місто|с|пос|аг|g|grad|selo)\.\s*([^\s,،\n|\d][^,،\n|\d]*?)(?=\s*(?:[,،\n|]|\d|$))"
    r"|([^\s,،\n|]+)\s+(?:қ\.|қаласы)"
)
_CITY_ZH = re.compile(r"([一-鿿]{2,8}?市)")
_ADMIN_ZH = re.compile(r"[省市区县镇乡]|自治区")
_NUMBER_AFTER_STREET = re.compile(r"[\s,„“\x22»]*(\d{1,5}(?:/\d{1,4})?[А-Яа-яA-Za-z]?)\b")

_POSTCODES = {
    "RU": r"\d{6}",
    "BY": r"2\d{5}",
    "KZ": r"[A-Z]\d{2}[A-Z]\d[A-Z]\d|\d{6}",
    "UA": r"\d{5}",
    "BG": r"\d{4}",
    "MK": r"\d{4}",
    "RS": r"\d{5}",
    "IR": r"\d{5}-?\d{5}",
    "CN": r"\d{6}",
    "TW": r"\d{3}(?:\d{2,3})?",
    "SA": r"\d{5}",
    "EG": r"\d{7}|\d{5}",
    "JO": r"\d{5}",
    "IQ": r"\d{5}",
    "MA": r"\d{5}",
    "DZ": r"\d{5}",
}
_ARABIC_SCRIPT = re.compile(r"[؀-ۿ]")
_PERSIAN = re.compile(r"[پچژگکی]|خیابان|کوچه|پلاک|طبقه|واحد|استان")
_HAN = re.compile(r"[一-鿿]")
_TRADITIONAL = re.compile(r"[臺號樓區縣鄉鎮]")
_CYRILLIC = re.compile(r"[Ѐ-ӿ]")
_LATIN_MARKERS = re.compile(r"(?<![\w])(ul|vul|bul|kv|korp|dom|g|d)\.\s?\S")


def normalize(text: str) -> str:
    """Full-width to half-width, Persian/Arabic-Indic digits to 0-9, tatweel and joiner marks out."""
    return _TATWEEL_ZWNJ.sub("", unicodedata.normalize("NFKC", text).translate(_DIGITS))


def guess_country(text: str) -> str | None:
    """ISO alpha-2 from the script and the country's own words; None when the text gives no sign."""
    if _HAN.search(text):
        return "TW" if _TRADITIONAL.search(text) else "CN"
    if _ARABIC_SCRIPT.search(text):
        return "IR" if _PERSIAN.search(text) else None
    if _CYRILLIC.search(text):
        lower = text.lower()
        if re.search(r"[әғқңөұүһ]|көшесі|даңғылы", lower):
            return "KZ"
        if re.search(r"[ѓќѕ]", lower):
            return "MK"
        if re.search(r"[ђћ]", lower):
            return "RS"
        if re.search(r"[јљњџ]", lower):
            return "MK" if re.search(r"(?<!\d)\d{4}(?!\d)", text) else "RS"
        if re.search(r"[іїєґ]|\bвул\b|\bбуд\b|\bм\.", lower):
            return "UA"
        if re.search(r"\bж\.\s?к\b|\bбл\.|\bап\.|\bвх\.|\bгр\.?\s", lower):
            return "BG"
        if re.search(r"\bаг\.|\bвобл\b", lower) or re.search(r"(?<!\d)2\d{5}(?!\d)", text):
            return "BY"
        if re.search(r"\bобл\.|\bр-н\b|\bкорп\.|\bстр\.|\bпр-кт\b|росси", lower):
            return "RU"
        return None  # `г. …, ул. …, д. …` is written the same in Russia, Belarus and Kazakhstan
    return None


def is_world_address(text: str) -> bool:
    """Written in a script or with markers the US parser doesn't read."""
    if _CYRILLIC.search(text) or _ARABIC_SCRIPT.search(text) or _HAN.search(text):
        return True
    return len(set(_LATIN_MARKERS.findall(text))) >= 2  # `ul. … d. 5, kv. 7`; one `d.` may be an initial


def _first(*matches: re.Match[str] | None) -> str | None:
    for match in matches:
        if match:
            return next((group for group in match.groups() if group), None)
    return None


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = re.sub(r"\s+", " ", value).strip(" .,،-|\"'«»„“”")
    return value.upper() or None


def _postcode(text: str, country: str | None, *, taken: list[str]) -> str | None:
    pattern = _POSTCODES.get(country or "", r"\d{4,7}|\d{5}-\d{5}")
    for match in re.finditer(rf"(?<![\w-])({pattern})(?![\w-])", text):
        if match.group(1) not in taken:
            return match.group(1).replace("-", "") if country == "IR" else match.group(1)
    return None


def _city_beside(text: str, postcode: str | None) -> str | None:
    """A city written without a marker: next to the postcode (`1680 София`, `125075, Москва`) or last (`…, Београд`)."""
    word = r"([^\W\d_][^\d,،\n|]*?)"
    if postcode and (
        match := re.search(rf"{re.escape(postcode)}[\s,]+{word}(?=\s*(?:[,،\n|]|$))", text)
        or re.search(rf"(?:^|[,،\n|]\s*){word}\s+{re.escape(postcode)}(?!\d)", text)
    ):
        return match.group(1)
    last = re.split(r"[,،\n|]", text)[-1].strip()
    return last if re.fullmatch(r"[^\W\d_][^\W\d_ -]*(?:[ -][^\W\d_]+){0,2}", last) else None


def parse_world_address(text: str) -> dict | None:
    """The parts of a non-US address as `ParsedAddress` fields, or None without a house/box and a street, city or postcode."""
    flat = normalize(text)
    country = guess_country(flat)
    house = _first(_PO_BOX.search(flat))
    house = f"PO BOX {house}" if house else _first(_HOUSE.search(flat), _HOUSE_ZH.search(flat))
    unit = _first(_UNIT.search(flat), _UNIT_ZH.search(flat))
    before = _STREET_BEFORE.search(flat)
    street = _first(_STREET_ZH.search(flat), _STREET_FA_AR.search(flat), before, _STREET_AFTER.search(flat))
    if not house and before and (number := _NUMBER_AFTER_STREET.match(flat, before.end())):
        house = number.group(1)  # `вул. Володимирська, 60`, `бул. „…“ 15`: the number follows the street
    city = _first(_CITY_ZH.search(flat), _CITY.search(flat))
    if street and _HAN.search(street):
        street = _ADMIN_ZH.split(street)[-1]  # `广东省深圳市南山区科发路` -> `科发路`
    if city and _HAN.search(city):
        city = re.split("省|自治区", city)[-1]
    postcode = _postcode(flat, country, taken=re.findall(r"\d+", f"{house or ''} {unit or ''}"))
    city = city or _city_beside(flat, postcode)
    house, unit, street, city = (_clean(part) for part in (house, unit, street, city))
    if not house or not (street or city or postcode):
        return None
    return {
        "house_number": house.replace(" ", "") if not house.startswith("PO BOX") else house,
        "street": street,
        "unit": unit,
        "city": city,
        "postcode": postcode,
        "country": country,
    }
