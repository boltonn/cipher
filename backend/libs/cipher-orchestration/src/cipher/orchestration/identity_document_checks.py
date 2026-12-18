"""An MRZ as text, checked: what an analyst sees while correcting a document, and what a correction stores.

`check_mrz` parses the lines with pyiddoc (every check digit, look-alike repairs) and tests field values
against the MRZ's printed check digits, so a corrected number or date shows at once whether the MRZ
vouches for it. Pure: no database, no OCR.
"""

from datetime import date

from pyiddoc import MrzError, MrzResult, field_check_digit, parse

from cipher.schemas.identity.identity_document import (
    DocumentFieldName,
    IdentityDocumentFields,
    MrzCheck,
    MrzCheckResult,
    MrzFormat,
    MrzRepair,
)

CHECKED_BY = {
    "document_number": "document_number",
    "date_of_birth": "date_of_birth",
    "date_of_expiry": "date_of_expiry",
    "personal_number": "personal_number",
}
"""Field → the MRZ check digit that covers it."""


def mrz_values(zone: MrzResult) -> dict[str, str]:
    """The values an MRZ states, by field name (dates ISO, possibly partial)."""
    values = {
        "issuing_country": zone.issuing_country,
        "document_number": zone.document_number,
        "personal_number": zone.personal_number,
        "surname": zone.surname or None,
        "given_names": zone.given_names or None,
        "nationality": zone.nationality,
        "sex": zone.sex.value if zone.sex else None,
        "date_of_birth": zone.date_of_birth.iso() if zone.date_of_birth else None,
        "date_of_expiry": zone.date_of_expiry.iso() if zone.date_of_expiry else None,
    }
    return {name: value for name, value in values.items() if value}


def _plain(value: object) -> str:
    return "".join(str(value).upper().split())


def _field_checks(zone: MrzResult, fields: IdentityDocumentFields) -> dict[DocumentFieldName, MrzCheck]:
    """A field reading what the MRZ states takes the MRZ's own check (fillers inside a number stay counted)."""
    printed = {check.check: check for check in zone.checks}
    stated = mrz_values(zone)
    out: dict[DocumentFieldName, MrzCheck] = {}
    for name, check_name in CHECKED_BY.items():
        value, check = getattr(fields, name), printed.get(check_name)
        if not value or check is None:
            continue
        if name in stated and _plain(value if isinstance(value, str) else value.isoformat()) == _plain(stated[name]):
            out[DocumentFieldName(name)] = MrzCheck(**check.model_dump())
            continue
        computed = field_check_digit(name, str(value))
        is_valid = computed is not None and (check.digit == computed or (check.digit == "<" and computed == "0"))
        out[DocumentFieldName(name)] = MrzCheck(**(check.model_dump() | {"computed": computed, "is_valid": is_valid}))
    return out


def check_mrz(mrz: str | None, *, fields: IdentityDocumentFields | None = None) -> MrzCheckResult:
    """Parse MRZ text (one line per line) and test `fields` against its check digits; empty text checks nothing."""
    lines = [line for line in (mrz or "").splitlines() if line.strip()]
    if not lines:
        return MrzCheckResult()
    try:
        zone = parse(lines)
    except MrzError as error:
        return MrzCheckResult(error=str(error))
    return MrzCheckResult(
        mrz="\n".join(zone.lines),
        mrz_format=MrzFormat(zone.format.value),
        is_mrz_valid=zone.is_valid,
        is_name_truncated=zone.is_name_truncated,
        mrz_checks=[MrzCheck.model_validate(check.model_dump()) for check in zone.checks],
        mrz_repairs=[MrzRepair.model_validate(repair.model_dump()) for repair in zone.repairs],
        values=_vouched_values(zone),
        field_checks=_field_checks(zone, fields) if fields else {},
    )


def _is_full_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _vouched_values(zone: MrzResult) -> dict[DocumentFieldName, str]:
    """What the MRZ states and can stand behind, by field.

    A checked field only when its check passes; country, sex and the name's MRZ spelling only when every
    check passes; dates only when whole.
    """
    passed = {check.check for check in zone.checks if check.is_valid}
    values = {
        name: value
        for name, value in mrz_values(zone).items()
        if name not in ("surname", "given_names")
        and (CHECKED_BY[name] in passed if name in CHECKED_BY else zone.is_valid)
        and (not name.startswith("date_") or _is_full_date(value))
    }
    if zone.is_valid:
        values |= {"surname_mrz": zone.surname, "given_names_mrz": zone.given_names}
    return {DocumentFieldName(name): value for name, value in values.items() if value}
