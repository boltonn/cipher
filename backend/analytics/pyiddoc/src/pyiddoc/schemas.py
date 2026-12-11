"""What a machine-readable zone says, and which of its checks hold."""

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, Field


class MrzFormat(StrEnum):
    """Layouts of ICAO 9303 (plus national layouts that are not ICAO)."""

    TD1 = "td1"  # ID card, 3 lines of 30
    TD2 = "td2"  # 2 lines of 36
    TD3 = "td3"  # passport, 2 lines of 44
    MRV_A = "mrv_a"  # visa, 2 lines of 44
    MRV_B = "mrv_b"  # visa, 2 lines of 36
    FRA_ID = "fra_id"  # French national ID card issued before 2021, 2 lines of 36, not ICAO


class DocumentType(StrEnum):
    """What kind of document; the MRZ document code gives a first guess."""

    PASSPORT = "passport"
    IDENTITY_CARD = "identity_card"
    RESIDENCE_PERMIT = "residence_permit"
    VISA = "visa"
    DRIVING_LICENCE = "driving_licence"
    TRAVEL_DOCUMENT = "travel_document"
    OTHER = "other"


class Sex(StrEnum):
    """Sex as the MRZ states it; `X` and `<` both mean unspecified."""

    FEMALE = "female"
    MALE = "male"
    UNSPECIFIED = "unspecified"


class DatePrecision(StrEnum):
    """How much of a date the document states; unknown parts are never filled in."""

    DAY = "day"
    MONTH = "month"
    YEAR = "year"


class PartialDate(BaseModel):
    """A document date whose day or month (or year) may be unknown (`<<` in the MRZ)."""

    year: int | None = Field(default=None)
    month: int | None = Field(default=None)
    day: int | None = Field(default=None)
    raw: str = Field(description="The six MRZ characters, YYMMDD")

    @property
    def precision(self) -> DatePrecision | None:
        """Day, month or year precision; None when even the year is unknown."""
        if self.year is None:
            return None
        if self.month is None:
            return DatePrecision.YEAR
        return DatePrecision.MONTH if self.day is None else DatePrecision.DAY

    def iso(self) -> str | None:
        """`YYYY-MM-DD`, or `YYYY-MM` / `YYYY` when later parts are unknown; None without a year."""
        if self.year is None:
            return None
        if self.month is None:
            return f"{self.year:04d}"
        if self.day is None:
            return f"{self.year:04d}-{self.month:02d}"
        return f"{self.year:04d}-{self.month:02d}-{self.day:02d}"

    def to_date(self) -> date | None:
        """The full date, only when every part is known and valid."""
        if self.year is None or self.month is None or self.day is None:
            return None
        try:
            return date(self.year, self.month, self.day)
        except ValueError:
            return None


class MrzCheck(BaseModel):
    """One check over the zone: a check digit (ICAO or national) or a cross-check.

    `line` is 1-based; `start`/`end` are the 0-based character range the check covers on that line, and
    `digit_position` is where the printed check digit sits. Composite checks span several lines, so
    they give only the digit's position.
    """

    check: str = Field(description="document_number, date_of_birth, date_of_expiry, personal_number, composite …")
    scheme: str = Field(default="icao_9303", description="icao_9303, or the national rule that defines it")
    line: int | None = Field(default=None)
    start: int | None = Field(default=None)
    end: int | None = Field(default=None)
    digit_position: int | None = Field(default=None)
    digit: str | None = Field(default=None, description="The printed check digit")
    computed: str | None = Field(default=None)
    is_valid: bool


class MrzRepair(BaseModel):
    """One character changed from what the OCR read; `line` is 1-based, `position` 0-based."""

    line: int
    position: int
    read: str
    repaired: str


class MrzResult(BaseModel):
    """A parsed zone. Names and numbers have their `<` fillers removed; `lines` are as repaired."""

    format: MrzFormat
    document_code: str = Field(description="The first two characters (P<, ID, IR, V< …)")
    document_type: DocumentType
    issuing_country: str
    document_number: str
    personal_number: str | None = Field(default=None)
    optional_data: list[str] = Field(default_factory=list, description="Optional data fields, fillers removed")
    surname: str
    given_names: str
    is_name_truncated: bool = Field(default=False, description="The name fills its field, so it may be cut")
    nationality: str | None = Field(default=None)
    date_of_birth: PartialDate | None = Field(default=None)
    sex: Sex | None = Field(default=None)
    date_of_expiry: PartialDate | None = Field(default=None)
    country_rule: str | None = Field(default=None, description="The national rule that parsed or extended it")
    details: dict[str, str] = Field(default_factory=dict, description="Fields only a national rule defines")
    lines: list[str]
    lines_read: list[str] = Field(description="The lines as the OCR read them, after whitespace cleanup")
    checks: list[MrzCheck]
    repairs: list[MrzRepair] = Field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        """Every check passes."""
        return all(check.is_valid for check in self.checks)

    def checked_fields(self) -> dict[str, str]:
        """Values the checks vouch for: number and dates by their own checks; codes and sex when every check passes.

        Names are never included: no check covers them.
        """
        passed = {check.check for check in self.checks if check.is_valid}
        fields: dict[str, str] = {}
        if self.document_number and "document_number" in passed:
            fields["document_number"] = self.document_number
        for name in ("date_of_birth", "date_of_expiry"):
            value = getattr(self, name)
            if value and value.to_date() and name in passed:
                fields[name] = value.to_date().isoformat()
        if self.is_valid:
            for name in ("issuing_country", "nationality", "personal_number"):
                if getattr(self, name):
                    fields[name] = getattr(self, name)
            if self.sex:
                fields["sex"] = self.sex.value
        return fields
