"""Replace the people, organizations and addresses in labelled real text with fakes of the same shape.

Training text keeps how the real data is written -- casing, initials, `Last, First`, possessives, glued
punctuation, suffix words, digit counts, line breaks -- while every person, organization and street
address becomes a fake drawn from large, mixed pools (Faker's Latin-script locales, the gazetteer's US
towns), so no small set of fakes repeats. Places keep their real names: geography is public.

One email keeps one fake per real name word (`Greg Wexley` ... `Wexley` -> `Ana Kovač` ... `Kovač`), and a
real name word left unlabelled elsewhere in the text is replaced too. Emails and URLs are blanked the way
`nerd` blanks them before inference; long digit runs (phones, IDs) get random digits.
"""

import random
import re
from dataclasses import dataclass, field
from functools import cache

from cipher.places.address import STREET_SUFFIXES, US_STATES
from nerd.model import _mask

PERSON, ORG, PLACE, ADDRESS = "person.name", "organization.name", "location.name", "location.address"
NAME_LOCALES = {
    "en_US": 8,
    "en_GB": 2,
    "en_IE": 1,
    "en_IN": 2,
    "en_NG": 1,
    "es_MX": 2,
    "es_ES": 1,
    "pt_BR": 1,
    "fr_FR": 1,
    "de_DE": 1,
    "it_IT": 1,
    "pl_PL": 1,
    "nl_NL": 1,
    "hr_HR": 1,
    "tr_TR": 1,
    "vi_VN": 1,
    "id_ID": 1,
}
_NAME_WORD = re.compile(r"[^\W\d_]+(?:['’-](?![sS]\b)[^\W\d_]+)*")  # `Wexley's` -> `Wexley` + `'s`
_ORG_KEEP = frozenset(
    [
        "inc",
        "incorporated",
        "llc",
        "llp",
        "lp",
        "ltd",
        "limited",
        "corp",
        "corporation",
        "co",
        "company",
        "plc",
        "gmbh",
        "ag",
        "sa",
        "pllc",
        "pc",
        "pa",
        "group",
        "holdings",
        "partners",
        "associates",
        "bank",
        "university",
        "college",
        "school",
        "high",
        "middle",
        "elementary",
        "academy",
        "institute",
        "hospital",
        "clinic",
        "health",
        "medical",
        "center",
        "centre",
        "church",
        "club",
        "fc",
        "sc",
        "united",
        "team",
        "boys",
        "girls",
        "soccer",
        "football",
        "league",
        "association",
        "foundation",
        "society",
        "council",
        "committee",
        "agency",
        "office",
        "department",
        "ministry",
        "services",
        "solutions",
        "systems",
        "technologies",
        "technology",
        "consulting",
        "labs",
        "lab",
        "studio",
        "studios",
        "media",
        "news",
        "press",
        "publishing",
        "insurance",
        "financial",
        "capital",
        "realty",
        "properties",
        "international",
        "global",
        "national",
        "american",
        "the",
        "of",
        "and",
        "for",
        "at",
        "in",
        "on",
        "de",
        "la",
        "le",
        "du",
    ]
)
_ADDRESS_KEEP = (
    frozenset(word.casefold() for word in STREET_SUFFIXES)
    | frozenset(code.casefold() for code in US_STATES)
    | frozenset(
        [
            "apt",
            "apartment",
            "unit",
            "ste",
            "suite",
            "fl",
            "floor",
            "rm",
            "room",
            "bldg",
            "building",
            "po",
            "p",
            "o",
            "box",
            "pmb",
            "n",
            "s",
            "e",
            "w",
            "ne",
            "nw",
            "se",
            "sw",
            "north",
            "south",
            "east",
            "west",
            "usa",
            "us",
            "u",
            "s",
            "a",
            "united",
            "states",
            "america",
            "lot",
            "tower",
            "south",
            "north",
            "st",
            "nd",
            "rd",
            "th",
        ]
    )
)
_US_STATE_NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan",
    "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming",
}  # fmt: skip
_LONG_DIGITS = re.compile(r"\d(?:[\d\s().-]{4,}\d)")


@dataclass(frozen=True)
class Span:
    """A labelled span of a text."""

    start: int
    end: int
    label: str


@cache
def _faker(locale: str):  # noqa: ANN202 -- faker is an optional, offline-installed extra
    from faker import Faker

    return Faker(locale)


def shape_like(fake: str, real: str) -> str:
    """`fake` in `real`'s casing: `WEXLEY`, `wexley`, `Wexley`."""
    if real.isupper() and len(real) > 1:
        return fake.upper()
    if real.islower():
        return fake.lower()
    return fake[:1].upper() + fake[1:]


def digits_like(real: str, rng: random.Random) -> str:
    """Random digits in `real`'s shape: separators kept, a leading zero kept, the first digit never 0 otherwise."""
    out = []
    for i, ch in enumerate(real):
        if not ch.isdigit():
            out.append(ch)
        elif i == 0 and ch != "0":
            out.append(str(rng.randint(1, 9)))
        else:
            out.append("0" if i == 0 else str(rng.randint(0, 9)))
    return "".join(out)


@cache
def _us_towns() -> list[tuple[str, str]]:
    """(town, state code) of every US place in the gazetteer."""
    from cipher.places import Gazetteer
    from cipher.places.gazetteer import PlaceKind

    return [
        (place.name, place.admin1_code)
        for place in Gazetteer.load().places(kind=PlaceKind.CITY)
        if place.country_code == "US" and place.admin1_code in _US_STATE_NAMES
    ]


@dataclass
class DocSwapper:
    """One text's fakes, kept consistent across its mentions."""

    rng: random.Random
    given_names: frozenset[str]
    common_words: frozenset[str] = frozenset()
    tokens: dict[str, str] = field(default_factory=dict)
    orgs: dict[str, str] = field(default_factory=dict)
    addresses: dict[str, str] = field(default_factory=dict)
    locale: str = ""

    def _locale(self) -> str:
        locales, weights = zip(*NAME_LOCALES.items(), strict=True)
        return self.rng.choices(locales, weights=weights)[0]

    def _name_token(self, real: str, *, given: bool, locale: str) -> str:
        key = real.casefold()
        if key not in self.tokens:
            fake = _faker(locale)
            fake.seed_instance(self.rng.random())
            value = fake.first_name() if given else fake.last_name()
            self.tokens[key] = value.split()[0]
        return shape_like(self.tokens[key], real)

    def person(self, text: str) -> str:
        """A fake name in `text`'s shape, reusing this text's fake for any name word seen before."""
        words = list(_NAME_WORD.finditer(text))
        locale = self._locale()
        comma = "," in text
        out, pos = [], 0
        for i, word in enumerate(words):
            real = word.group()
            if len(real) == 1:  # an initial
                given = True
                fake_initial = self.tokens.setdefault(f"initial:{real.casefold()}", chr(self.rng.randint(65, 90)))
                replacement = shape_like(fake_initial, real)
            else:
                if len(words) == 1:
                    given = real.casefold() in self.given_names
                else:
                    given = i > 0 if comma else i < len(words) - 1
                replacement = self._name_token(real, given=given, locale=locale)
            out.append(text[pos : word.start()] + replacement)
            pos = word.end()
        return "".join(out) + text[pos:]

    def organization(self, text: str) -> str:
        """`text` with its distinctive words swapped; generic and ordinary words (`Inc`, `of`, `Space`) kept.

        A word already swapped in a person name keeps that fake (`Wexley` and `Wexley Soccer Club`).
        """
        if text in self.orgs:
            return self.orgs[text]
        fake = _faker(self._locale())
        fake.seed_instance(self.rng.random())

        def swap(match: re.Match[str]) -> str:
            word = match.group()
            key = word.casefold().strip(".")
            if key in _ORG_KEEP or key in self.common_words:
                return word
            if key in self.tokens:
                return shape_like(self.tokens[key], word)
            if word.isupper() and len(word) <= 5:
                return "".join(chr(self.rng.randint(65, 90)) for _ in word)
            return shape_like(fake.last_name().split()[0], word)

        self.orgs[text] = _NAME_WORD.sub(swap, text)
        return self.orgs[text]

    def address(self, text: str) -> str:
        """`text` with numbers, street name and town swapped; suffixes, units and separators kept."""
        if text in self.addresses:
            return self.addresses[text]
        town, state = self.rng.choice(_us_towns())
        state_name = _US_STATE_NAMES.get(state, state)
        fake = _faker("en_US")
        fake.seed_instance(self.rng.random())
        out = _replace_state_and_town(text, town=town, state=state, state_name=state_name)
        town_words = {w.casefold() for w in f"{town} {state_name}".replace(",", " ").split()}
        out = re.sub(r"\d+", lambda m: digits_like(m.group(), self.rng), out)

        def swap(match: re.Match[str]) -> str:
            word = match.group()
            if len(word) <= 2 or word.casefold() in _ADDRESS_KEEP or word.casefold() in town_words:
                return word
            return shape_like(fake.last_name().split()[0], word)

        self.addresses[text] = _NAME_WORD.sub(swap, out)
        return self.addresses[text]


def _replace_state_and_town(text: str, *, town: str, state: str, state_name: str) -> str:
    """The town before a state and the state itself (code or full name, its casing kept) swapped."""
    codes = "|".join(US_STATES)
    names = "|".join(re.escape(n) for n in _US_STATE_NAMES.values())
    pattern = re.compile(rf"([^\W\d_][^\W\d_ .'-]*(?:[ .'-]+[^\W\d_]+){{0,3}})(\s*,?\s*)\b({codes}|(?i:{names}))\b")
    matches = list(pattern.finditer(text))
    if not matches:
        return text
    match = matches[-1]  # the last state-like word is the address's state
    real_state = match.group(3)
    new_state = state if len(real_state) == 2 else state_name
    new_town = town.split(",")[0]
    return (
        text[: match.start(1)]
        + shape_like(new_town, match.group(1).split()[-1] if match.group(1).isupper() else match.group(1))
        + match.group(2)
        + shape_like(new_state, real_state)
        + text[match.end(3) :]
    )


def clean_spans(text: str, spans: list[Span]) -> list[Span]:
    """Overlaps resolved (longer wins), and address pieces split only by separators joined into one span."""
    kept: list[Span] = []
    for span in sorted(spans, key=lambda s: (s.start, -(s.end - s.start))):
        if kept and span.start < kept[-1].end:
            continue
        if (
            kept
            and span.label == ADDRESS == kept[-1].label
            and re.fullmatch(r"[\s,|·•/-]*", text[kept[-1].end : span.start])
        ):
            kept[-1] = Span(kept[-1].start, span.end, ADDRESS)
            continue
        if span.label == PERSON and (
            "@" in text[span.start : span.end] or re.search(r"\d", text[span.start : span.end])
        ):
            continue
        kept.append(span)
    return kept


def swap_text(
    text: str, spans: list[Span], *, rng: random.Random, given_names: frozenset[str], common_words: frozenset[str]
) -> tuple[str, list[Span]]:
    """The text with fakes in place of every person, organization and address, and the spans moved with them.

    Args:
        text: The real text.
        spans: Its labelled spans (`clean_spans` first).
        rng: Seeded per text, so a rerun makes the same fakes.
        given_names: Lower-cased given names, to tell a lone `Greg` (given) from a lone `Wexley` (surname).
        common_words: Lower-cased words seen in lower case often enough to be ordinary words (`will`, `mark`),
            which are never treated as a leftover name outside a span.
    """
    swapper = DocSwapper(rng=rng, given_names=given_names, common_words=common_words)
    pieces: list[str] = []
    new_spans: list[Span] = []
    pos = shift = 0
    for span in spans:
        surface = text[span.start : span.end]
        if span.label == PERSON:
            replacement = swapper.person(surface)
        elif span.label == ORG:
            replacement = swapper.organization(surface)
        elif span.label == ADDRESS:
            replacement = swapper.address(surface)
        else:
            replacement = surface
        pieces.append(text[pos : span.start])
        start = span.start + shift
        pieces.append(replacement)
        new_spans.append(Span(start, start + len(replacement), span.label))
        shift += len(replacement) - len(surface)
        pos = span.end
    pieces.append(text[pos:])
    return _scrub_outside("".join(pieces), new_spans, swapper=swapper, rng=rng, common_words=common_words)


def _scrub_outside(
    text: str, spans: list[Span], *, swapper: DocSwapper, rng: random.Random, common_words: frozenset[str]
) -> tuple[str, list[Span]]:
    """Outside the spans: leftover real name words swapped, digit runs randomized, emails/URLs blanked."""
    inside = [False] * len(text)
    for span in spans:
        inside[span.start : span.end] = [True] * (span.end - span.start)
    edits: list[tuple[int, int, str]] = []
    for match in _NAME_WORD.finditer(text):
        word, key = match.group(), match.group().casefold()
        if not inside[match.start()] and key in swapper.tokens and key not in common_words:
            edits.append((match.start(), match.end(), shape_like(swapper.tokens[key], word)))
    for match in _LONG_DIGITS.finditer(text):
        if not inside[match.start()] and sum(ch.isdigit() for ch in match.group()) >= 6:
            edits.append((match.start(), match.end(), digits_like(match.group(), rng)))
    edits.sort()
    out: list[str] = []
    pos = 0
    moved = list(spans)
    for start, end, new in edits:
        if start < pos:
            continue
        out += [text[pos:start], new]
        pos = end
        delta = len(new) - (end - start)
        moved = [Span(s.start + delta, s.end + delta, s.label) if s.start >= end else s for s in moved]
    out.append(text[pos:])
    return _mask("".join(out)), moved
