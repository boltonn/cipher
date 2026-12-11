"""MRZ layouts as data: where each field sits, what characters it may hold, and which checks cover it.

Positions are 0-based `(line, start, end)` with `end` exclusive; lines are 0-based here and 1-based in
results. Sources: ICAO Doc 9303 parts 4 (TD3), 5 (TD1), 6 (TD2) and 7 (MRV-A / MRV-B).
"""

from dataclasses import dataclass, field
from enum import StrEnum

from pyiddoc.schemas import MrzFormat


class Kind(StrEnum):
    """What a position may hold; repair maps look-alike characters towards it."""

    CODE = "code"  # document code: letters or `<`
    ALPHA = "alpha"  # country codes, sex: letters or `<`
    DIGIT = "digit"  # dates and check digits: digits or `<`
    ALNUM = "alnum"  # numbers and optional data
    NAME = "name"  # letters and `<`


@dataclass(frozen=True)
class Span:
    line: int
    start: int
    end: int


@dataclass(frozen=True)
class FieldSpec:
    name: str
    span: Span
    kind: Kind


@dataclass(frozen=True)
class CheckSpec:
    """A check digit at `digit` over the concatenated `spans`."""

    name: str
    spans: tuple[Span, ...]
    digit: tuple[int, int]
    repairs: tuple[str, ...] = ()  # ALNUM fields whose look-alikes may be swapped to satisfy it


@dataclass(frozen=True)
class Layout:
    format: MrzFormat
    line_lengths: tuple[int, ...]
    fields: tuple[FieldSpec, ...]
    checks: tuple[CheckSpec, ...]
    padded_lines: tuple[int, ...]  # lines ending in fillers, padded when the OCR dropped trailing `<`
    extended_number: Span | None = None  # optional data that continues a long document number
    data_line_index: int = 1
    extra: dict[str, str] = field(default_factory=dict)

    def field(self, name: str) -> FieldSpec | None:
        """The field called `name`, if this layout has one."""
        return next((spec for spec in self.fields if spec.name == name), None)


def _two_line(fmt: MrzFormat, width: int, *, with_checks: bool) -> Layout:
    """TD3, TD2, MRV-A and MRV-B share their first 28 characters of line 2."""
    optional_end = width - 2 if with_checks and width == 44 else width - 1 if with_checks else width
    fields = (
        FieldSpec("document_code", Span(0, 0, 2), Kind.CODE),
        FieldSpec("issuing_country", Span(0, 2, 5), Kind.ALPHA),
        FieldSpec("name", Span(0, 5, width), Kind.NAME),
        FieldSpec("document_number", Span(1, 0, 9), Kind.ALNUM),
        FieldSpec("nationality", Span(1, 10, 13), Kind.ALPHA),
        FieldSpec("date_of_birth", Span(1, 13, 19), Kind.DIGIT),
        FieldSpec("sex", Span(1, 20, 21), Kind.ALPHA),
        FieldSpec("date_of_expiry", Span(1, 21, 27), Kind.DIGIT),
        FieldSpec("optional_data", Span(1, 28, optional_end), Kind.ALNUM),
    )
    checks = [
        CheckSpec("document_number", (Span(1, 0, 9),), (1, 9), ("document_number",)),
        CheckSpec("date_of_birth", (Span(1, 13, 19),), (1, 19)),
        CheckSpec("date_of_expiry", (Span(1, 21, 27),), (1, 27)),
    ]
    if with_checks and width == 44:
        checks.append(CheckSpec("personal_number", (Span(1, 28, 42),), (1, 42), ("optional_data",)))
    if with_checks:
        checks.append(
            CheckSpec(
                "composite",
                (Span(1, 0, 10), Span(1, 13, 20), Span(1, 21, width - 1)),
                (1, width - 1),
                ("document_number", "optional_data"),
            )
        )
    return Layout(
        format=fmt,
        line_lengths=(width, width),
        fields=fields,
        checks=tuple(checks),
        padded_lines=(0,) if with_checks else (0, 1),
        extended_number=Span(1, 28, 35) if fmt == MrzFormat.TD2 else None,
    )


TD3 = _two_line(MrzFormat.TD3, 44, with_checks=True)
TD2 = _two_line(MrzFormat.TD2, 36, with_checks=True)
MRV_A = _two_line(MrzFormat.MRV_A, 44, with_checks=False)
MRV_B = _two_line(MrzFormat.MRV_B, 36, with_checks=False)

TD1 = Layout(
    format=MrzFormat.TD1,
    line_lengths=(30, 30, 30),
    fields=(
        FieldSpec("document_code", Span(0, 0, 2), Kind.CODE),
        FieldSpec("issuing_country", Span(0, 2, 5), Kind.ALPHA),
        FieldSpec("document_number", Span(0, 5, 14), Kind.ALNUM),
        FieldSpec("optional_data", Span(0, 15, 30), Kind.ALNUM),
        FieldSpec("date_of_birth", Span(1, 0, 6), Kind.DIGIT),
        FieldSpec("sex", Span(1, 7, 8), Kind.ALPHA),
        FieldSpec("date_of_expiry", Span(1, 8, 14), Kind.DIGIT),
        FieldSpec("nationality", Span(1, 15, 18), Kind.ALPHA),
        FieldSpec("optional_data_2", Span(1, 18, 29), Kind.ALNUM),
        FieldSpec("name", Span(2, 0, 30), Kind.NAME),
    ),
    checks=(
        CheckSpec("document_number", (Span(0, 5, 14),), (0, 14), ("document_number",)),
        CheckSpec("date_of_birth", (Span(1, 0, 6),), (1, 6)),
        CheckSpec("date_of_expiry", (Span(1, 8, 14),), (1, 14)),
        CheckSpec(
            "composite",
            (Span(0, 5, 30), Span(1, 0, 7), Span(1, 8, 15), Span(1, 18, 29)),
            (1, 29),
            ("document_number", "optional_data", "optional_data_2"),
        ),
    ),
    padded_lines=(0, 2),
    extended_number=Span(0, 15, 30),
)

# French national ID card issued before 2021 (Carte nationale d'identité): not ICAO. Line 1 holds the
# surname and a 6-character office code; line 2 a 12-character number (YYMM + department + office +
# sequence), given names, date of birth and sex. The last digit checks both lines.
FRA_ID = Layout(
    format=MrzFormat.FRA_ID,
    line_lengths=(36, 36),
    fields=(
        FieldSpec("document_code", Span(0, 0, 2), Kind.CODE),
        FieldSpec("issuing_country", Span(0, 2, 5), Kind.ALPHA),
        FieldSpec("surname", Span(0, 5, 30), Kind.NAME),
        FieldSpec("office_code", Span(0, 30, 36), Kind.ALNUM),
        FieldSpec("document_number", Span(1, 0, 12), Kind.ALNUM),
        FieldSpec("given_names", Span(1, 13, 27), Kind.NAME),
        FieldSpec("date_of_birth", Span(1, 27, 33), Kind.DIGIT),
        FieldSpec("sex", Span(1, 34, 35), Kind.ALPHA),
    ),
    checks=(
        CheckSpec("document_number", (Span(1, 0, 12),), (1, 12), ("document_number",)),
        CheckSpec("date_of_birth", (Span(1, 27, 33),), (1, 33)),
        CheckSpec("composite", (Span(0, 0, 36), Span(1, 0, 35)), (1, 35), ("document_number",)),
    ),
    padded_lines=(),
)

LAYOUTS = {layout.format: layout for layout in (TD1, TD2, TD3, MRV_A, MRV_B, FRA_ID)}
