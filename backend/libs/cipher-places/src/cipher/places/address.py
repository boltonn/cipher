"""Street addresses: parse the printed forms (letters, forms, licences) and tell when two are one place.

Offline and rule-based, for US-style addresses (house number, street, city, state, ZIP), which is what
envelopes, letterheads and US documents print; addresses in Cyrillic, Arabic, Persian or Chinese, or
transliterated with `ul.` / `d.` / `kv.`, go to `address_world`. An address split over lines (`12 Quillfield Ln` /
`Thistlebury, DE 19998`), glued onto one line, or followed by junk (a phone number, `USA`) parses the same.

Two readings of one address rarely agree letter for letter (`Quillfield Ln` vs a misread `QUILLFIELD LO`,
ZIP `19998` vs a misread `19948`), so `same_address` asks for the same house number and either the same
ZIP or the same city and state, and no contradicting street name.
"""

import re

from pydantic import BaseModel, Field

from cipher.places.address_world import is_world_address, parse_world_address

US_STATES = frozenset(
    [
        "AL",
        "AK",
        "AZ",
        "AR",
        "CA",
        "CO",
        "CT",
        "DE",
        "DC",
        "FL",
        "GA",
        "HI",
        "ID",
        "IL",
        "IN",
        "IA",
        "KS",
        "KY",
        "LA",
        "ME",
        "MD",
        "MA",
        "MI",
        "MN",
        "MS",
        "MO",
        "MT",
        "NE",
        "NV",
        "NH",
        "NJ",
        "NM",
        "NY",
        "NC",
        "ND",
        "OH",
        "OK",
        "OR",
        "PA",
        "RI",
        "SC",
        "SD",
        "TN",
        "TX",
        "UT",
        "VT",
        "VA",
        "WA",
        "WV",
        "WI",
        "WY",
        "PR",
        "GU",
        "VI",
        "AS",
        "MP",
    ]
)
STREET_SUFFIXES = {
    "ALLEY": "ALY",
    "AVENUE": "AVE",
    "AV": "AVE",
    "BOULEVARD": "BLVD",
    "CIRCLE": "CIR",
    "COURT": "CT",
    "DRIVE": "DR",
    "EXPRESSWAY": "EXPY",
    "HIGHWAY": "HWY",
    "LANE": "LN",
    "PARKWAY": "PKWY",
    "PLACE": "PL",
    "PLAZA": "PLZ",
    "ROAD": "RD",
    "SQUARE": "SQ",
    "STREET": "ST",
    "TERRACE": "TER",
    "TRAIL": "TRL",
    "TURNPIKE": "TPKE",
    "WAY": "WAY",
} | {
    short: short
    for short in (
        [
            "ALY",
            "AVE",
            "BLVD",
            "CIR",
            "CT",
            "DR",
            "EXPY",
            "HWY",
            "LN",
            "PKWY",
            "PL",
            "PLZ",
            "RD",
            "SQ",
            "ST",
            "TER",
            "TRL",
            "TPKE",
            "WAY",
            "PIKE",
            "RUN",
            "ROW",
        ]
    )
}
_UNIT_WORDS = frozenset({"APT", "APARTMENT", "UNIT", "STE", "SUITE", "#", "FL", "FLOOR", "RM", "ROOM"})

_ZIP = re.compile(r"\b(\d{5})(?:-?(\d{4}))?\b")
_HOUSE = re.compile(r"(?<![\w-])(\d{1,6}[A-Z]?)\s+(?=[A-Z])")
_PO_BOX = re.compile(r"\bP\s*O\s*BOX\s+(\d{1,7})\b")
_BREAKS = re.compile(r"\s*(?:[\r\n|>]+\s*)+")


class ParsedAddress(BaseModel):
    """The parts of one street address, upper-cased, the street suffix in its USPS short form."""

    house_number: str = Field(description="`418`, `12B`")
    street: str | None = Field(default=None, description="`QUILLFIELD LN`")
    unit: str | None = Field(default=None, description="`APT 403`")
    city: str | None = Field(default=None)
    state: str | None = Field(default=None, description="US state code")
    postcode: str | None = Field(default=None, description="ZIP or the country's postcode")
    country: str | None = Field(default=None, description="ISO 3166-1 alpha-2 when known")

    @property
    def street_line(self) -> str:
        """`418 QUILLFIELD LN APT 4`; the number after a street outside the Latin script (`ЛЕСНАЯ 5`)."""
        if self.street and not self.street.isascii() and not self.house_number.startswith("PO BOX"):
            return " ".join(part for part in (self.street, self.house_number, self.unit) if part)
        return " ".join(part for part in (self.house_number, self.street, self.unit) if part)

    @property
    def label(self) -> str:
        """`418 QUILLFIELD LN, THISTLEBURY, DE 19998`."""
        place = " ".join(part for part in (self.state, self.postcode) if part)
        return ", ".join(part for part in (self.street_line, self.city, place) if part)

    @property
    def key(self) -> str:
        """Groups readings of one address: house number with city and state, else with the ZIP."""
        if self.city and self.state:
            return f"{self.house_number}|{self.city}|{self.state}"
        return f"{self.house_number}|{self.postcode or self.city or ''}"


def _street(words: list[str]) -> tuple[str | None, str | None, list[str]]:
    """(street, unit, words left) from the words after the house number."""
    for index, word in enumerate(words):
        if word in STREET_SUFFIXES and index > 0:
            street = " ".join([*words[:index], STREET_SUFFIXES[word]])
            rest = words[index + 1 :]
            if rest and (rest[0] in _UNIT_WORDS or rest[0].startswith("#")):
                unit_words = rest[:2] if rest[0] in _UNIT_WORDS else rest[:1]
                return (
                    street,
                    " ".join(unit_words).replace("APARTMENT", "APT").replace("SUITE", "STE"),
                    rest[len(unit_words) :],
                )
            if rest and re.fullmatch(r"\d{1,5}[A-Z]?", rest[0]):
                return street, rest[0], rest[1:]
            return street, None, rest
    return None, None, words


def parse_address(text: str) -> ParsedAddress | None:
    """The address in `text`, or None without a house number and a city or ZIP.

    Args:
        text: An address as printed, on one line or several; text before the house number and after
            the ZIP (labels, phone numbers, `USA`) is ignored.
    """
    if is_world_address(text) and (parts := parse_world_address(text)):
        return ParsedAddress.model_validate(parts)
    flat = _BREAKS.sub(" , ", text.upper()).replace(".", " ")
    flat = re.sub(r"\s*,\s*", " , ", flat)
    house, box = _HOUSE.search(flat), _PO_BOX.search(flat)
    if box and (not house or box.start() <= house.start()):
        house_number, start = f"PO BOX {box.group(1)}", box.end()
    elif house:
        house_number, start = house.group(1), house.end()
    else:
        return None
    zip_match = next((z for z in _ZIP.finditer(flat, start) if z.start() > start), None)
    body = flat[start : zip_match.start() if zip_match else len(flat)]
    segments = [segment.split() for segment in body.split(" , ")]
    segments = [segment for segment in segments if segment]
    if not segments:
        return None
    words = [word for segment in segments for word in segment]
    state = None
    if zip_match and words and words[-1] in US_STATES:
        state = words[-1]
    elif not zip_match:
        state_at = next((i for i in range(len(words) - 1, 0, -1) if words[i] in US_STATES), None)
        if state_at is not None:
            state, words = words[state_at], words[: state_at + 1]
            segments = _cut(segments, state_at + 1)
    head = segments[0]
    street, unit, rest = (None, None, []) if house_number.startswith("PO BOX") else _street(head)
    city_words: list[str]
    if house_number.startswith("PO BOX"):
        city_words = [word for word in words if word != state]
    elif street is None:
        street, unit, rest = _street(words[: len(words) - (1 if state else 0)])
        city_words = rest
    else:
        city_words = rest + [w for s in segments[1:] for w in s]
    if state and city_words and city_words[-1] == state:
        city_words = city_words[:-1]
    if street is None and not house_number.startswith("PO BOX"):
        later = [w for s in segments[1:] for w in s if w != state]
        if later:  # `12 Quillfield Ro | Thistlebury, DE`: the line break ends the street
            street, city_words = " ".join(head), later
        elif len(head) >= 2 and (state or zip_match):  # `12 QUILLFIELD RO THISTLEBURY, DE`: the last word is the city
            street, city_words = " ".join(w for w in head[:-1] if w != state), [head[-1]]
    city = " ".join(city_words).strip(" ,") or None
    if city and (len(city) > 40 or any(ch.isdigit() for ch in city)):
        city = None
    postcode = zip_match.group(1) if zip_match else None
    if not (city or postcode):
        return None
    return ParsedAddress(
        house_number=house_number,
        street=street,
        unit=unit,
        city=city,
        state=state,
        postcode=postcode,
        country="US"
        if state or (zip_match and re.search(r"\b(USA?|UNITED STATES)\b", flat[zip_match.end() :]))
        else None,
    )


def _cut(segments: list[list[str]], word_count: int) -> list[list[str]]:
    kept, total = [], 0
    for segment in segments:
        if total >= word_count:
            break
        kept.append(segment[: word_count - total])
        total += len(kept[-1])
    return kept


def same_address(a: ParsedAddress, b: ParsedAddress) -> bool:
    """One place read twice: same house number, the same ZIP or city and state, streets that don't differ."""
    if a.house_number != b.house_number:
        return False
    if a.street and b.street and a.street.split()[0] != b.street.split()[0]:
        return False
    if a.unit and b.unit and a.unit != b.unit:
        return False
    same_city = bool(a.city and b.city and a.city == b.city and (a.state == b.state or not (a.state and b.state)))
    return same_city or bool(a.postcode and a.postcode == b.postcode)
