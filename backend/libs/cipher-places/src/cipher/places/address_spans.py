"""Address spans made whole: grown to the printed address, pieces joined, run-ons cut, missed ones found.

Labellers and NER models cut addresses short (`Street 13th floor, San Francisco CA 94105`), split them at line
breaks, tag their town and state as place names, run on into the next word (`… CA 95131 For`) or skip them.
`repair_addresses` makes each address one span from its house number (or PO box) to its postcode and country, and
`find_us_addresses` finds US street addresses nobody labelled; `complete_addresses` does both. A changed extent is
kept only when `parse_address` reads a house number and a street or box in it.

Spans are `(start, end, label)`; labels other than the address and place-name labels (nerd's `location.address`
and `location.name` by default) pass through untouched.
"""

import re
from typing import NamedTuple

from cipher.places.address import US_STATES, parse_address


class LabelledSpan(NamedTuple):
    """A labelled character span of a text."""

    start: int
    end: int
    label: str


# between two pieces of one address: separators and at most one line break
_SEPARATORS = re.compile(r"[ \t,|·•/–-]*(?:\r?\n[ \t,|·•/–-]*)?")
_HOUSE_BEFORE = re.compile(r"(?:(?<=\s)|^)(?:\d{1,6}[A-Za-z]?(?:[-/]\d{1,5})?|P\.?\s?O\.?\s+Box\s+\d{1,7},?)[ \t]+$")
_COUNTRY = r"(?:U\.?S\.?A?\.?|United States(?: of America)?|Canada|United Kingdom|U\.?K\.?|Ireland|Australia)"
_STATE = r"(?-i:" + "|".join(sorted(US_STATES, key=len, reverse=True)) + r")"  # `IN`, never `in`
_TAIL_PIECE = re.compile(
    r"[ \t,|·•]*(?:\r?\n[ \t]*)?"
    rf"(?:\d{{5}}(?:[-–]\d{{4}})?(?![\w-])|{_STATE}\.?(?!\w)|{_COUNTRY}(?!\w)"
    r"|(?:Suite|Ste\.?|Unit|Apt\.?|Floor|Fl\.?|Room|Rm\.?|PMB)[ \t]+[\w-]+|#[ \t]?[\w-]+|\d{1,3}(?:st|nd|rd|th)[ \t]+[Ff]loor)",
    re.IGNORECASE,
)
_CITY_STATE_ZIP = re.compile(  # `, Thistlebury, CA 94199` on the same line or the next
    r"[ \t]*[,|·•]?[ \t]*(?:\r?\n[ \t]*)?[A-Z][\w .'-]{1,40}?,?[ \t]+"
    rf"{_STATE}\.?,?[ \t]+\d{{5}}(?:[-–]\d{{4}})?(?![\w-])"
)
_END = re.compile(rf"(?:\d{{5}}(?:[-–]\d{{4}})?|{_COUNTRY})(?![\w-])", re.IGNORECASE)
_LEAD_WORDS = re.compile(r"(?:[a-z][\w']*\s+|(?:Address|Location|Office|Mail|HQ)s?:\s*)+")
_SUFFIX = (
    r"(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Dr|Drive|Ln|Lane|Way|Pkwy|Parkway|Pl|Place|Ct|Court|Hwy|Highway"
    r"|Cir|Circle|Ter|Terrace|Sq|Square|Plaza|Broadway|Trail|Trl|Loop|Pike)"
)
_US_ADDRESS = re.compile(
    r"(?<![\w-])\d{1,6}[A-Za-z]?(?:-\d{1,5})?[ \t]+(?:[NSEW]\.?[ \t]+|(?:North|South|East|West)[ \t]+)?"
    rf"(?:[A-Z0-9][\w'.-]*[ \t]+){{0,4}}{_SUFFIX}\b\.?[^\n]{{0,80}}?(?:\r?\n[^\n]{{0,60}}?)?"
    rf"\b{_STATE}\.?,?[ \t]+\d{{5}}(?:[-–]\d{{4}})?(?![\w-])"
)


def _reads_as_address(surface: str) -> bool:
    parsed = parse_address(surface)
    return parsed is not None and bool(parsed.street or parsed.house_number.startswith("PO BOX"))


def _grow(text: str, start: int, end: int) -> tuple[int, int]:
    while start > 0 and text[start - 1].isalnum():  # a piece that starts inside a word (`21` of `1521`)
        start -= 1
    if house := _HOUSE_BEFORE.search(text, max(0, start - 30), start):
        start = house.start()
    while piece := _TAIL_PIECE.match(text, end) or _CITY_STATE_ZIP.match(text, end):
        end = piece.end()
    return start, end


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    if (lead := _LEAD_WORDS.match(text, start, end)) and re.match(r"\d", text[lead.end() : end]):
        start = lead.end()  # `located at 2211 …`, `Address: 12 …`
    last_end = None
    for match in _END.finditer(text, start, end):
        last_end = match.end()
    if last_end is not None and re.search(r"\w", text[last_end:end]):  # `… CA 95131 For`, `…⏎Privacy`, `…⏎1040`
        end = last_end
    while end > start and not text[end - 1].isalnum() and text[end - 1] not in ".)":
        end -= 1
    return start, end


def repair_addresses(
    text: str, spans: list[LabelledSpan], *, address: str = "location.address", place: str = "location.name"
) -> list[LabelledSpan]:
    """`spans` with each address grown, joined and trimmed to the whole printed address.

    A run of address and place-name pieces with only separators between them is one candidate; it becomes one
    address when it holds an address piece or grew, and `parse_address` reads it. Place names a new address covers
    are dropped; other labels are kept.
    """
    ordered = sorted((LabelledSpan(*s) for s in spans), key=lambda s: (s.start, s.end))
    out: list[LabelledSpan] = []
    i = 0
    while i < len(ordered):
        if ordered[i].label not in (address, place):
            out.append(ordered[i])
            i += 1
            continue
        group = [ordered[i]]
        j = i + 1
        while (
            j < len(ordered)
            and ordered[j].label in (address, place)
            and _SEPARATORS.fullmatch(text, group[-1].end, ordered[j].start)
        ):
            group.append(ordered[j])
            j += 1
        # `Commonwealth of Virginia 2300 Pimmit Drive …`: a place name before the house number isn't part of it
        while len(group) > 1 and group[0].label == place and text[group[1].start].isdigit():
            out.append(group.pop(0))
        first, last = group[0].start, max(s.end for s in group)
        start, end = _trim(text, *_grow(text, first, last))
        worth = any(s.label == address for s in group) or len(group) > 1 or (start, end) != (first, last)
        if worth and start < end and _reads_as_address(text[start:end]):
            out.append(LabelledSpan(start, end, address))
            i = j
            while i < len(ordered) and ordered[i].start < end:
                if ordered[i].label not in (address, place):
                    out.append(ordered[i])
                i += 1
            continue
        out.append(group[0])
        i += 1
    return sorted(set(out), key=lambda s: (s.start, s.end))


def find_us_addresses(text: str, *, address: str = "location.address") -> list[LabelledSpan]:
    """US street addresses ending in a state and ZIP, as whole printed addresses, that `parse_address` reads."""
    found: list[LabelledSpan] = []
    for match in _US_ADDRESS.finditer(text):
        start, end = _trim(text, *_grow(text, match.start(), match.end()))
        if start < end and _reads_as_address(text[start:end]):
            found.append(LabelledSpan(start, end, address))
    return found


def complete_addresses(
    text: str, spans: list[LabelledSpan], *, address: str = "location.address", place: str = "location.name"
) -> list[LabelledSpan]:
    """`repair_addresses`, then every US address found added, over place names and address pieces inside it.

    An address that overlaps a person, organization or product label, or runs past an address label, is left out.
    """
    out = repair_addresses(text, spans, address=address, place=place)
    for found in find_us_addresses(text, address=address):
        touching = [s for s in out if s.start < found.end and found.start < s.end]
        inside = all(s.label in (address, place) and found.start <= s.start and s.end <= found.end for s in touching)
        if inside and not any(s.label == address and (s.start, s.end) == (found.start, found.end) for s in touching):
            out = [s for s in out if s not in touching] + [found]
    return sorted(out, key=lambda s: (s.start, s.end))
