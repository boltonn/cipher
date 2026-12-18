"""Find, repair and parse machine-readable zones (ICAO 9303 and national layouts).

Every check is kept with the characters it covers, so a reviewer sees exactly which part fails.
OCR misreads are repaired only where the layout says what a position must hold (a digit, a letter,
a filler), or where swapping look-alike characters in a number is the one change that makes its checks
pass; each change is recorded.
"""

import itertools
import re
from datetime import date

from pyiddoc.countries import apply_rules, normalize_country
from pyiddoc.layouts import LAYOUTS, Kind, Layout, Span
from pyiddoc.schemas import DocumentType, MrzCheck, MrzFormat, MrzRepair, MrzResult, PartialDate, Sex

_WEIGHTS = (7, 3, 1)
_FILLER_LOOKALIKES = str.maketrans({"«": "<", "‹": "<", "〈": "<", "≪": "<", "く": "<", "-": "<"})
_MARKUP = re.compile(r"^[\s#>*|]+|[\s|]+$")  # markdown headings, quotes, table pipes around an OCR line
_FRAGMENT = re.compile(r"^[A-Z0-9<]{5,}$")
_TO_DIGIT = {"O": "0", "Q": "0", "D": "0", "U": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "G": "6", "B": "8"}
_TO_LETTER = {"0": "O", "1": "I", "2": "Z", "5": "S", "6": "G", "8": "B"}
_SWAPS = {"0": "O", "O": "0", "1": "I", "I": "1", "2": "Z", "Z": "2", "5": "S", "S": "5", "8": "B", "B": "8"}
_MAX_SWAPS = 10  # look-alike positions tried in one number (2**10 candidates)
_LINE = re.compile(r"^[A-Z0-9<]+$")


class MrzError(ValueError):
    """The lines are not a machine-readable zone this module can read."""


def char_value(char: str) -> int:
    """ICAO 9303 part 3 value of one character: digits as is, A=10 … Z=35, `<` = 0."""
    if char.isdigit():
        return int(char)
    if "A" <= char <= "Z":
        return ord(char) - 55
    if char == "<":
        return 0
    raise MrzError(f"{char!r} cannot appear in an MRZ")


def check_digit(text: str) -> str:
    """The 7-3-1 weighted check digit of `text`."""
    return str(sum(char_value(c) * _WEIGHTS[i % 3] for i, c in enumerate(text)) % 10)


def field_check_digit(name: str, value: str) -> str | None:
    """The check digit `value` would carry in the MRZ field `name`, or None if it can't be written in an MRZ.

    Dates (ISO) are written YYMMDD; numbers upper-cased without spaces.
    """
    try:
        if name.startswith("date_"):
            return check_digit(date.fromisoformat(value[:10]).strftime("%y%m%d"))
        return check_digit("".join(value.upper().split()))
    except (ValueError, MrzError):
        return None


def clean_line(line: str) -> str:
    """Upper-case, filler look-alikes to `<`, markdown escapes (a backslash before `<`) and whitespace removed."""
    return re.sub(r"[\s\\]+", "", line.upper().translate(_FILLER_LOOKALIKES))


def detect_format(lines: list[str]) -> MrzFormat:
    """Layout from the line count, lengths and document code."""
    width = max(len(line) for line in lines)
    if len(lines) == 3:
        return MrzFormat.TD1
    if len(lines) != 2:
        raise MrzError(
            f"{len(lines)} line{'s' if len(lines) != 1 else ''}; an MRZ has 2 (passport, visa) or 3 (ID card)"
        )
    long = abs(width - 44) < abs(width - 36)
    if lines[0].startswith("V"):
        return MrzFormat.MRV_A if long else MrzFormat.MRV_B
    if not long and lines[0].startswith("IDFRA") and any(c.isdigit() for c in lines[0][30:36]):
        return MrzFormat.FRA_ID
    return MrzFormat.TD3 if long else MrzFormat.TD2


def _fit_lengths(lines: list[str], layout: Layout) -> list[str]:
    """Pad lines whose trailing fillers the OCR dropped; trim surplus trailing fillers."""
    fitted = []
    for index, (line, width) in enumerate(zip(lines, layout.line_lengths, strict=True)):
        if len(line) > width and line[width:].strip("<") == "":
            line = line[:width]
        elif len(line) < width and index in layout.padded_lines:
            line = line.ljust(width, "<")
        if len(line) != width:
            raise MrzError(f"line {index + 1} has {len(line)} characters, {layout.format} needs {width}")
        fitted.append(line)
    return fitted


class _Zone:
    """Mutable lines plus the repairs made to them."""

    def __init__(self, lines: list[str]) -> None:
        self.lines = [list(line) for line in lines]
        self.repairs: list[MrzRepair] = []

    def text(self, span: Span) -> str:
        return "".join(self.lines[span.line][span.start : span.end])

    def set(self, line: int, position: int, char: str) -> None:
        read = self.lines[line][position]
        if read == char:
            return
        self.lines[line][position] = char
        self.repairs.append(MrzRepair(line=line + 1, position=position, read=read, repaired=char))

    def joined(self) -> list[str]:
        return ["".join(line) for line in self.lines]


def _repair_kinds(zone: _Zone, layout: Layout) -> None:
    """Map look-alikes towards what each position must hold."""
    digit_spans = [spec.span for spec in layout.fields if spec.kind == Kind.DIGIT]
    digit_spans += [Span(c.digit[0], c.digit[1], c.digit[1] + 1) for c in layout.checks]
    for span in digit_spans:
        for position in range(span.start, span.end):
            char = zone.lines[span.line][position]
            if char in _TO_DIGIT:
                zone.set(span.line, position, _TO_DIGIT[char])
    for spec in layout.fields:
        span = spec.span
        if spec.kind in (Kind.ALPHA, Kind.CODE):
            for position in range(span.start, span.end):
                char = zone.lines[span.line][position]
                if char in _TO_LETTER:
                    zone.set(span.line, position, _TO_LETTER[char])
        elif spec.kind == Kind.NAME:
            _repair_name_fillers(zone, span)


def _repair_name_fillers(zone: _Zone, span: Span) -> None:
    """Fillers the OCR read as letters, in a name field.

    - K, C or E inside a run of fillers (`<<K<`, `<K<<`) is a filler.
    - A tail of only K and `<` holding at least three K's means this OCR reads every filler as K: the
      tail becomes fillers, and when the name then has no `<<`, its first `KK` is the separator. A name
      really ending in K keeps it unless the tail has three or more (ERIK<<<, LEE<<< and ERICK<<< are
      left alone).
    """
    line = zone.lines[span.line]
    for position in range(span.start, span.end):
        before = "".join(line[max(span.start, position - 2) : position])
        after = "".join(line[position + 1 : min(span.end, position + 3)])
        is_in_filler_run = (before.endswith("<") and after.startswith("<")) and ("<<" in (before, after))
        at_end = position == span.end - 1 and before == "<<"
        if line[position] in "KCE" and (is_in_filler_run or at_end):
            zone.set(span.line, position, "<")
    text = zone.text(span)
    tail = re.search(r"[K<]*$", text)
    if tail is None or tail.group().count("K") < 3:
        return
    for position in range(span.start + tail.start(), span.end):
        zone.set(span.line, position, "<")
    name = text[: tail.start()]
    separator = name.find("KK")
    if "<<" not in name and separator > 0:
        zone.set(span.line, span.start + separator, "<")
        zone.set(span.line, span.start + separator + 1, "<")


def _evaluate(zone: _Zone, check_spec) -> tuple[str, str, bool]:
    covered = "".join(zone.text(span) for span in check_spec.spans)
    printed = zone.lines[check_spec.digit[0]][check_spec.digit[1]]
    computed = check_digit(covered)
    return printed, computed, (printed == "<" and computed == "0") or printed == computed


def _repair_numbers(zone: _Zone, layout: Layout) -> None:
    """Swap look-alikes (0/O, 1/I, 2/Z, 5/S, 8/B) in numbers when one smallest change settles them.

    A number is left as read when no change satisfies every check over it, when two equally small
    changes do, or when it is a long number continued in the optional data (its check is elsewhere).
    """
    for spec in layout.fields:
        if spec.kind != Kind.ALNUM or (spec.name == "document_number" and _is_extended(zone, layout)):
            continue
        checks = [c for c in layout.checks if spec.name in c.repairs]
        if not checks or all(_evaluate(zone, c)[2] for c in checks):
            continue
        span = spec.span
        positions = [p for p in range(span.start, span.end) if zone.lines[span.line][p] in _SWAPS][:_MAX_SWAPS]
        original = {p: zone.lines[span.line][p] for p in positions}
        passing: list[tuple[int, tuple[int, ...]]] = []
        for size in range(1, len(positions) + 1):
            for swapped in itertools.combinations(positions, size):
                for p in swapped:
                    zone.lines[span.line][p] = _SWAPS[original[p]]
                if all(_evaluate(zone, c)[2] for c in checks):
                    passing.append((size, swapped))
                for p in swapped:
                    zone.lines[span.line][p] = original[p]
            if passing:
                break
        if len(passing) == 1:
            for p in passing[0][1]:
                zone.set(span.line, p, _SWAPS[original[p]])


def _is_extended(zone: _Zone, layout: Layout) -> bool:
    """A long document number: `<` where its check digit belongs, the rest in the optional data."""
    if layout.extended_number is None:
        return False
    line, position = layout.checks[0].digit
    return zone.lines[line][position] == "<"


def _checks(zone: _Zone, layout: Layout) -> list[MrzCheck]:
    checks = []
    for spec in layout.checks:
        printed, computed, is_valid = _evaluate(zone, spec)
        single = spec.spans[0] if len(spec.spans) == 1 else None
        checks.append(
            MrzCheck(
                check=spec.name,
                line=spec.digit[0] + 1,
                start=single.start if single else None,
                end=single.end if single else None,
                digit_position=spec.digit[1],
                digit=printed,
                computed=computed,
                is_valid=is_valid,
            )
        )
    return checks


def _date(raw: str, *, is_expiry: bool) -> PartialDate:
    """YYMMDD with `<` for unknown parts.

    Birth years after this year belong to the last century; expiry years from 70 on to the 1900s.
    """

    def part(text: str) -> int | None:
        return int(text) if text.isdigit() else None

    yy, month, day = part(raw[0:2]), part(raw[2:4]), part(raw[4:6])
    year = None
    if yy is not None:
        if is_expiry:
            year = 1900 + yy if yy >= 70 else 2000 + yy
        else:
            year = 1900 + yy if yy > date.today().year % 100 else 2000 + yy
    return PartialDate(year=year, month=month if year is not None else None, day=day if month else None, raw=raw)


def _name(text: str) -> tuple[str, str, bool]:
    """`SURNAME<<GIVEN<NAMES<<<` → surname, given names, and whether the name fills its field."""
    is_truncated = not text.endswith("<")
    primary, _, secondary = text.partition("<<")
    return " ".join(primary.replace("<", " ").split()), " ".join(secondary.replace("<", " ").split()), is_truncated


def _document_type(code: str) -> DocumentType:
    if code.startswith("P"):
        return DocumentType.PASSPORT
    if code.startswith("V"):
        return DocumentType.VISA
    if code[0] in "IAC" and code[1:2] in ("R", "P"):
        return DocumentType.RESIDENCE_PERMIT
    if code[0] in "IAC":
        return DocumentType.IDENTITY_CARD
    return DocumentType.OTHER


_SEX = {"M": Sex.MALE, "F": Sex.FEMALE, "X": Sex.UNSPECIFIED, "<": Sex.UNSPECIFIED}


def parse(lines: list[str]) -> MrzResult:
    """Parse 2 or 3 MRZ lines (as OCR'd) into fields, every check, and the repairs made.

    Raises:
        MrzError: The lines do not fit any known layout.
    """
    read = [clean_line(line) for line in lines if clean_line(line)]
    layout = LAYOUTS[detect_format(read)]
    fitted = _fit_lengths(read, layout)
    for line in fitted:
        if not _LINE.match(line):
            raise MrzError(f"unexpected characters in {line!r}")
    zone = _Zone(fitted)
    _repair_kinds(zone, layout)
    _repair_numbers(zone, layout)

    def text(name: str) -> str:
        spec = layout.field(name)
        return zone.text(spec.span) if spec else ""

    number = text("document_number")
    optional = [text("optional_data"), text("optional_data_2")]
    checks = _checks(zone, layout)
    if (extended := layout.extended_number) is not None and _is_extended(zone, layout):
        # A long number continues in the optional data, followed by its own check digit.
        continuation = zone.text(extended).split("<", 1)[0]
        number, digit = number + continuation[:-1], continuation[-1:]
        computed = check_digit(number)
        checks[0] = checks[0].model_copy(update={"digit": digit, "computed": computed, "is_valid": digit == computed})
        optional[0] = optional[0][len(continuation) :]

    if layout.format == MrzFormat.FRA_ID:
        surname, given_names = text("surname").replace("<", " ").strip(), text("given_names")
        given_names = given_names.replace("<<", ", ").replace("<", " ").strip(" ,")
        is_truncated = not text("given_names").endswith("<")
        details = {"office_code": text("office_code").replace("<", "")}
    else:
        surname, given_names, is_truncated = _name(text("name"))
        details = {}

    expiry = text("date_of_expiry")
    nationality = text("nationality")
    result = MrzResult(
        format=layout.format,
        document_code=text("document_code"),
        document_type=_document_type(text("document_code")),
        issuing_country=normalize_country(text("issuing_country")),
        document_number=number.replace("<", ""),
        personal_number=optional[0].replace("<", "") or None if layout.format == MrzFormat.TD3 else None,
        optional_data=[part.replace("<", "") for part in optional if part.replace("<", "")],
        surname=surname,
        given_names=given_names,
        is_name_truncated=is_truncated,
        nationality=normalize_country(nationality) if nationality else None,
        date_of_birth=_date(text("date_of_birth"), is_expiry=False),
        sex=_SEX.get(text("sex")),
        date_of_expiry=_date(expiry, is_expiry=True) if expiry else None,
        details=details,
        lines=zone.joined(),
        lines_read=read,
        checks=checks,
        repairs=zone.repairs,
    )
    return apply_rules(result)


def _ocr_lines(text: str) -> list[str]:
    """OCR lines cleaned for MRZ finding, put back into MRZ lines where the OCR joined or split them.

    Two MRZ lines read as one (`LINE1 LINE2`) are split at the space; a line read as fragments
    (`P<UTOERIKSSON<<ANNA` / `KKKKKKKKKKK`) is joined when both pieces look like MRZ text (5+ characters
    with a filler, or a run of misread fillers).
    """
    lines: list[str] = []
    for raw in text.splitlines():
        raw = _MARKUP.sub("", raw)
        pieces = [clean_line(piece) for piece in raw.split()]
        if not pieces:
            continue  # markdown puts blank lines between the lines of a zone
        if len(pieces) > 1 and all(26 <= len(p) <= 48 and _LINE.match(p) for p in pieces):
            lines.extend(pieces)
        else:
            lines.append(clean_line(raw))
    joined: list[str] = []
    for line in lines:
        previous = joined[-1] if joined else ""
        if (
            _is_fragment(previous)
            and _is_fragment(line)
            and min(len(previous), len(line)) < 26
            and len(previous) + len(line) <= 46
        ):
            joined[-1] = previous + line
        else:
            joined.append(line)
    return joined


def _is_fragment(line: str) -> bool:
    return bool(_FRAGMENT.match(line)) and ("<" in line or "KKK" in line)


def find(text: str) -> list[MrzResult]:
    """Every MRZ in OCR text: runs of 2-3 consecutive lines that look like MRZ lines and parse."""
    lines = _ocr_lines(text)
    is_candidate = [26 <= len(line) <= 48 and bool(_LINE.match(line)) for line in lines]
    found, index = [], 0
    while index < len(lines):
        if not is_candidate[index]:
            index += 1
            continue
        end = index
        while end < len(lines) and is_candidate[end]:
            end += 1
        block = lines[index:end]
        if any("<" in line for line in block):
            found.extend(_parse_block(block))
        index = end
    return found


def _parse_block(block: list[str]) -> list[MrzResult]:
    """Split a run of candidate lines into zones; 3 lines of ~30 are TD1, otherwise pairs."""
    results, index = [], 0
    while index < len(block):
        size = 3 if len(block) - index >= 3 and all(len(line) <= 32 for line in block[index : index + 3]) else 2
        try:
            results.append(parse(block[index : index + size]))
            index += size
        except MrzError:
            index += 1
    return results
