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
from collections import Counter
from dataclasses import dataclass, field
from functools import cache
from typing import TYPE_CHECKING

from cipher.places.address import STREET_SUFFIXES, US_STATES
from nerd.model import _mask

PERSON, ORG, PLACE, ADDRESS = "person.name", "organization.name", "location.name", "location.address"
PRODUCT = "product.name"
if TYPE_CHECKING:
    from cipher.places import Gazetteer

NAME_LOCALES = {
    "en_US": 8,
    "en_GB": 2,
    "en_IE": 1,
    "en_IN": 2,
    "en_NG": 1,
    "en_AU": 1,
    "en_CA": 1,
    "en_KE": 1,
    "en_PK": 1,
    "en_PH": 1,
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
_FOREIGN_STREET_WORDS = frozenset(
    [
        "calle",
        "avenida",
        "avda",
        "carrera",
        "paseo",
        "plaza",
        "rua",
        "avenue",
        "rue",
        "boulevard",
        "chemin",
        "allée",
        "impasse",
        "via",
        "viale",
        "piazza",
        "corso",
        "vicolo",
        "strasse",
        "straße",
        "platz",
        "allee",
        "weg",
        "gasse",
        "ring",
        "damm",
        "ufer",
        "straat",
        "laan",
        "plein",
        "gracht",
        "kade",
        "weg",
        "ulica",
        "aleja",
        "plac",
        "osiedle",
        "vej",
        "gade",
        "gatan",
        "gata",
        "vägen",
        "katu",
        "tie",
        "utca",
        "út",
        "tér",
        "sokak",
        "caddesi",
        "cadde",
        "mahallesi",
        "sk",
        "cd",
        "mah",
    ]
)
_COMPOUND_STREET_ENDINGS = (
    "straße",
    "strasse",
    "str",
    "weg",
    "platz",
    "allee",
    "gasse",
    "ring",
    "damm",
    "ufer",
    "straat",
    "laan",
    "plein",
    "gracht",
    "vej",
    "gade",
    "gatan",
    "vägen",
    "katu",
    "tie",
    "utca",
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
    from faker import Faker  # noqa: PLC0415 -- optional extra

    return Faker(locale)


_LEGAL_SUFFIX = re.compile(
    r"(,?\s+(inc|llc|l\.l\.c|ltd|limited|corp|corporation|co|company|gmbh|plc|ag|pty|lp|llp))+\.?$"
)
_ONSETS = [
    "b",
    "bl",
    "br",
    "c",
    "ch",
    "cl",
    "cr",
    "d",
    "dr",
    "f",
    "fl",
    "fr",
    "g",
    "gl",
    "gr",
    "h",
    "j",
    "k",
    "kl",
    "l",
    "m",
    "n",
    "p",
    "pl",
    "pr",
    "qu",
    "r",
    "s",
    "sc",
    "sh",
    "sk",
    "sl",
    "sp",
    "st",
    "t",
    "tr",
    "v",
    "w",
    "z",
]
_VOWELS = ["a", "e", "i", "o", "u", "a", "e", "i", "o", "ai", "ea", "io", "ou", "y"]
_CODAS = [
    "n",
    "r",
    "s",
    "l",
    "x",
    "m",
    "nd",
    "rt",
    "st",
    "nt",
    "sk",
    "ck",
    "x",
    "ly",
    "ra",
    "ia",
    "on",
    "um",
    "ex",
    "is",
    "o",
    "a",
]


def org_key(name: str) -> str:
    """`The Wexley Group, Inc.` / `wexleygroup.com` / `Wexley Group's` -> `wexley group` / `wexleygroup`."""
    key = re.sub(r"\s+", " ", name).strip(" .,:;|·•-\"'“”").casefold()
    key = re.sub(r"[’']s$", "", key)
    key = re.sub(r"^the\s+", "", key)
    key = _LEGAL_SUFFIX.sub("", key)
    return re.sub(r"\.(com|ai|io|org|net|co)$", "", key).strip(" .,")


def brand_word(rng: random.Random) -> str:
    """An invented brand-like word (`Quindex`, `Velloria`), so fake organizations are not all surnames."""
    syllables = rng.choice([2, 2, 3])
    word = "".join(rng.choice(_ONSETS) + rng.choice(_VOWELS) for _ in range(syllables - 1)) + rng.choice(_CODAS)
    return word.capitalize()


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
def _gazetteer() -> "Gazetteer":
    from cipher.places import Gazetteer  # noqa: PLC0415 -- loaded only for address swaps

    return Gazetteer.load()


@cache
def _us_towns() -> list[tuple[str, str]]:
    """(town, state code) of every US place in the gazetteer."""
    from cipher.places.gazetteer import PlaceKind  # noqa: PLC0415 -- gazetteer loads only for address swaps

    return [
        (place.name, place.admin1_code)
        for place in _gazetteer().places(kind=PlaceKind.CITY)
        if place.country_code == "US" and place.admin1_code in _US_STATE_NAMES
    ]


@dataclass
class DocSwapper:
    """One text's fakes, kept consistent across its mentions."""

    rng: random.Random
    given_names: frozenset[str]
    common_words: frozenset[str] = frozenset()
    public_orgs: frozenset[str] = frozenset()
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

        A word already swapped in a person name keeps that fake (`Wexley` and `Wexley Soccer Club`). Surnames are
        used only beside a word that marks an organization, or `Quillpay Now` would come out as a person's name.
        """
        if text in self.orgs:
            return self.orgs[text]
        if org_key(text) in self.public_orgs:
            self.orgs[text] = text
            return text
        fake = _faker(self._locale())
        fake.seed_instance(self.rng.random())
        keys = [m.group().casefold().strip(".") for m in _NAME_WORD.finditer(text)]
        is_marked = any(key in _ORG_KEEP for key in keys)
        brand_like = self.rng.random() < 0.5 or not is_marked

        def swap(match: re.Match[str]) -> str:
            word = match.group()
            key = word.casefold().strip(".")
            if key in _ORG_KEEP or key in self.common_words:
                return word
            if key in self.tokens:
                return shape_like(self.tokens[key], word)
            if word.isupper() and len(word) <= 5:
                return "".join(chr(self.rng.randint(65, 90)) for _ in word)
            return shape_like(brand_word(self.rng) if brand_like else fake.last_name().split()[0], word)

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
        keep_from = len(out)
        if out == text and (found := _gazetteer().place_in_address(text)):
            keep_from = found[1]  # outside the US: the real town, region and country stay, the street is swapped
        out = re.sub(r"\d+", lambda m: digits_like(m.group(), self.rng), out)

        def swap(match: re.Match[str]) -> str:
            word = match.group()
            key = word.casefold()
            if match.start() >= keep_from or len(word) <= 2 or key in _ADDRESS_KEEP or key in town_words:
                return word
            if key in _FOREIGN_STREET_WORDS:
                return word
            stem = fake.last_name().split()[0]
            lower = word.lower()
            size = next((len(s) for s in _COMPOUND_STREET_ENDINGS if lower.endswith(s) and len(lower) > len(s) + 2), 0)
            return shape_like(stem, word[: len(word) - size]) + word[len(word) - size :]

        self.addresses[text] = _NAME_WORD.sub(swap, out)
        return self.addresses[text]


def _replace_state_and_town(text: str, *, town: str, state: str, state_name: str) -> str:
    """The town before a state and the state itself (code or full name, its casing kept) swapped."""
    codes = "|".join(US_STATES)
    names = "|".join(re.escape(n) for n in _US_STATE_NAMES.values())
    pattern = re.compile(rf"([^\W\d_][^\W\d_ .'-]*(?:[ .'-]+[^\W\d_]+){{0,3}})(\s*,?\s*)\b({codes}|(?i:{names}))\b")
    starts = [w.start() for w in re.finditer(r"\b[^\W\d_]", text)]
    matches = [m for start in starts if (m := pattern.match(text, start))]
    if not matches:
        return text
    with_zip = [m for m in matches if re.match(r"\s*\d{5}", text[m.end(3) :])]
    state_end = (with_zip or matches)[-1].end(3)  # the state before the ZIP, else the last state-like word
    match = next(m for m in matches if m.end(3) == state_end)  # the longest town before it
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


def _trim_address(text: str, span: Span) -> Span:
    surface = text[span.start : span.end]
    cut = surface.find("©")
    if cut < 0:
        return span
    end = span.start + len(surface[:cut].rstrip(" \t\n,|·•-"))
    return Span(span.start, end, span.label)


# capitalised words that follow a company's name without making a longer name (`Venmo Account`)
_GENERIC_AFTER_ORG = re.compile(
    r" (?:Account|Accounts|Privacy|Terms|User|Users|Customer|Customers|Support|Help|Agreement|Policy|Statement"
    r"|Website|App|Community|Rewards|Member|Members)\b"
)


def _stands_alone(text: str, start: int, end: int, *, before_generic: bool = False) -> bool:
    """`text[start:end]` is a name on its own: not part of an email, URL, handle, word or longer capitalised name.

    With `before_generic`, a generic capitalised word after it (`Account`, `Privacy Statement`) doesn't make a
    longer name: a company's name there is still the company.
    """
    before = text[start - 1] if start else " "
    after = text[end : end + 3]
    if before.isalnum() or before in "@/._-#":
        return False
    if after[:1].isalnum() or after[:1] in "@/_-" or re.match(r"\.\w", after):
        return False
    if before_generic and _GENERIC_AFTER_ORG.match(text, end):
        return True
    return not re.match(r" [A-Z][a-z]", after)


def corpus_names(
    labelled: list[tuple[str, list[Span]]],
    *,
    common_words: frozenset[str],
    label: str = ORG,
    min_labelled: int = 10,
    min_share: float = 0.2,
) -> frozenset[str]:
    """Names labelled `label` `min_labelled`+ times and in `min_share`+ of the places they stand alone.

    Leaves out ordinary words (`Target`, `Chase`) and names more often labelled as something else.
    """
    as_org: Counter[str] = Counter()
    as_other: Counter[str] = Counter()
    for text, spans in labelled:
        for span in spans:
            (as_org if span.label == label else as_other)[text[span.start : span.end]] += 1
    candidates = [
        name
        for name, n in as_org.items()
        if n >= min_labelled and len(name) > 1 and n > as_other[name] and name.casefold() not in common_words
    ]
    if not candidates:
        return frozenset()
    pattern = re.compile("|".join(re.escape(n) for n in sorted(candidates, key=len, reverse=True)))
    seen: Counter[str] = Counter()
    for text, _ in labelled:
        seen.update(m.group() for m in pattern.finditer(text) if _stands_alone(text, m.start(), m.end()))
    return frozenset(n for n in candidates if as_org[n] >= min_share * seen[n])


def consistent_names(
    text: str, spans: list[Span], *, label: str = ORG, corpus: frozenset[str] = frozenset()
) -> list[Span]:
    """`spans` plus `label` spans on free, standalone occurrences of known names of that label.

    Known: labelled `label` in this text or listed in `corpus` (labellers tag the same brand in one place and
    skip it in the next). An organization's name counts before a generic capitalised word too (`your
    Venmo Account`); longer known names (products) are labelled first, so `Venmo Debit Card` stays whole.
    """
    names = {text[s.start : s.end] for s in spans if s.label == label and s.end - s.start > 1}
    names |= {n for n in corpus if n in text}
    added: list[Span] = []
    taken = sorted((s.start, s.end) for s in spans)
    for name in sorted(names, key=len, reverse=True):
        for match in re.finditer(re.escape(name), text):
            start, end = match.span()
            if not _stands_alone(text, start, end, before_generic=label == ORG):
                continue
            if any(a < end and start < b for a, b in taken):
                continue
            added.append(Span(start, end, label))
            taken.append((start, end))
    return spans + added


KIND_LABEL = {"organization": ORG, "product": PRODUCT, "person": PERSON, "place": PLACE}


def relabel_orgs(text: str, spans: list[Span], *, kinds: dict[str, str]) -> list[Span]:
    """Organization spans relabelled by `kinds` (name -> `classify_orgs.py` kind); `not_a_name` ones dropped.

    An email address is never a name, whatever the verdict. A product span whose name is judged a company's own
    name becomes an organization (`your Venmo account`): a company's name is an organization wherever it appears.
    """
    relabelled: list[Span] = []
    for span in spans:
        surface = text[span.start : span.end]
        if kinds and span.label == ORG and "@" in surface:
            continue
        if span.label == PRODUCT and kinds.get(surface) == "organization":
            relabelled.append(Span(span.start, span.end, ORG))
            continue
        kind = kinds.get(surface) if span.label == ORG else None
        if kind is None or kind in KIND_LABEL:
            relabelled.append(Span(span.start, span.end, KIND_LABEL[kind]) if kind else span)
    return relabelled


# Lotus Notes routing glued after a name (`Greg Wexley/HOU/ECT@ECT`, `Greg Wexley@ENRON`): codes, never part of it
_NOTES_ROUTE = re.compile(
    r"(?<=[^\W\d_])(?:[/\\][A-Z][\w&.-]*(?: [A-Z][\w&.-]*)*(?:[/\\][\w&.-]+)*(?:@[\w.-]+)?|@[A-Z][\w-]*\b)"
)
# a line break, a tab or a run of spaces: names laid out in columns, never one name
_COLUMN_BREAK = re.compile(r"\n|\t| {3,}")


_DOT_RUN = re.compile(r"\.{3,}|…")
_GLUED_DIGITS = re.compile(r"(?<=[^\W\d_])\d+$")


def _name_parts(text: str, span: Span) -> list[Span]:
    """A name span cut before Notes routing and split at column breaks; parts without letters dropped.

    A run of dots (`Greg....sorry`) ends a name, as in `extract_entities`: only the first piece with a
    letter is kept. Digits glued to the end of a person's name (`Wexley2`, an address-book display name)
    are not part of it.
    """
    start, end = span.start, span.end
    for run in _DOT_RUN.finditer(text, start, end):
        if any(c.isalpha() for c in text[start : run.start()]):
            end = run.start()
            break
        start = run.end()
    if route := _NOTES_ROUTE.search(text, start, end):
        end = route.start()
    if span.label == PERSON and (digits := _GLUED_DIGITS.search(text, start, end)):
        end = digits.start()
    parts = []
    for gap in [*_COLUMN_BREAK.finditer(text, span.start, end), None]:
        part_end = gap.start() if gap else end
        piece = text[start:part_end]
        lead, trail = len(piece) - len(piece.lstrip(" ,;")), len(piece) - len(piece.rstrip(" ,;"))
        if any(c.isalpha() for c in piece):
            parts.append(Span(start + lead, part_end - trail, span.label))
        start = gap.end() if gap else end
    return parts


def clean_spans(text: str, spans: list[Span]) -> list[Span]:
    """Spans with overlaps resolved (longer wins) and addresses repaired.

    Address pieces split only by separators are joined into one span, and an address is cut before a `©`
    line it ran into. A name is cut at a run of dots and before Lotus Notes routing, and split where it runs
    across a column gap; a person's name loses digits glued to its end.
    """
    kept: list[Span] = []
    trimmed = [
        part
        for span in spans
        for part in ([_trim_address(text, span)] if span.label == ADDRESS else _name_parts(text, span))
    ]
    for span in sorted((s for s in trimmed if s.end > s.start), key=lambda s: (s.start, -(s.end - s.start))):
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
    text: str,
    spans: list[Span],
    *,
    rng: random.Random,
    given_names: frozenset[str],
    common_words: frozenset[str],
    public_orgs: frozenset[str] = frozenset(),
) -> tuple[str, list[Span]]:
    """The text with fakes in place of every person, organization and address, and the spans moved with them.

    Args:
        text: The real text.
        spans: Its labelled spans (`clean_spans` first).
        rng: Seeded per text, so a rerun makes the same fakes.
        given_names: Lower-cased given names, to tell a lone `Greg` (given) from a lone `Wexley` (surname).
        common_words: Lower-cased words seen in lower case often enough to be ordinary words (`will`, `mark`),
            which are never treated as a leftover name outside a span.
        public_orgs: `org_key`s of public organizations (brands, universities, agencies), kept as they are so
            the model still learns real names as organizations.
    """
    swapper = DocSwapper(rng=rng, given_names=given_names, common_words=common_words, public_orgs=public_orgs)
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
