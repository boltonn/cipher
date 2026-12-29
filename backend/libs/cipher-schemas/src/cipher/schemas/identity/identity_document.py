"""Identity documents found in a dataset: passports, ID cards, residence permits, visas, driving licences.

One row per document image (sha256 + page). Fields come from the machine-readable zone (MRZ, every check
kept), the model reading the printed zone, or an analyst's correction; `fields` says which, per field.
See docs/proposals/identity-documents.md.
"""

from datetime import date, datetime

from pydantic import Field

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas._base.detection import BoundingBox


class IdentityDocumentType(StrEnum):
    """What kind of document; the MRZ document code gives a first guess, the model a second."""

    PASSPORT = "passport"
    IDENTITY_CARD = "identity_card"
    RESIDENCE_PERMIT = "residence_permit"
    VISA = "visa"
    DRIVING_LICENCE = "driving_licence"
    TRAVEL_DOCUMENT = "travel_document"
    OTHER = "other"


class MrzFormat(StrEnum):
    """ICAO 9303 layouts, plus the French national ID card issued before 2021."""

    TD1 = "td1"
    TD2 = "td2"
    TD3 = "td3"
    MRV_A = "mrv_a"
    MRV_B = "mrv_b"
    FRA_ID = "fra_id"


class DocumentSex(StrEnum):
    """Sex as a document states it (`X` or `<` is unspecified)."""

    FEMALE = "female"
    MALE = "male"
    UNSPECIFIED = "unspecified"


class FieldSource(StrEnum):
    """Where a field's value came from."""

    MRZ = "mrz"
    LLM = "llm"
    OCR = "ocr"
    USER = "user"


class MrzCheck(BaseModel):
    """One check over the MRZ; `line` 1-based, `start`/`end` the characters it covers on that line."""

    check: str = Field(description="document_number, date_of_birth, date_of_expiry, personal_number, composite …")
    scheme: str = Field(default="icao_9303", description="Checksum scheme")
    line: int | None = Field(default=None, description="MRZ line (1-based)")
    start: int | None = Field(default=None, description="First character covered")
    end: int | None = Field(default=None, description="Last character covered")
    digit_position: int | None = Field(default=None, description="Position of the check digit on the line")
    digit: str | None = Field(default=None, description="The printed check digit")
    computed: str | None = Field(default=None, description="The check digit computed from the covered characters")
    is_valid: bool = Field(description="The printed digit matches the computed one")


class MrzRepair(BaseModel):
    """One character changed from what the OCR read."""

    line: int = Field(description="MRZ line (1-based)")
    position: int = Field(description="Character position on the line")
    read: str = Field(description="What the OCR read")
    repaired: str = Field(description="What it was changed to")


class DocumentFieldName(StrEnum):
    """A field of `IdentityDocumentFields` that has a provenance or can be corrected."""

    DOCUMENT_TYPE = "document_type"
    ISSUING_COUNTRY = "issuing_country"
    ISSUING_AUTHORITY = "issuing_authority"
    DOCUMENT_NUMBER = "document_number"
    PERSONAL_NUMBER = "personal_number"
    SURNAME = "surname"
    GIVEN_NAMES = "given_names"
    SURNAME_NATIVE = "surname_native"
    GIVEN_NAMES_NATIVE = "given_names_native"
    NATIVE_SCRIPT = "native_script"
    SURNAME_MRZ = "surname_mrz"
    GIVEN_NAMES_MRZ = "given_names_mrz"
    NATIONALITY = "nationality"
    DATE_OF_BIRTH = "date_of_birth"
    SEX = "sex"
    PLACE_OF_BIRTH = "place_of_birth"
    DATE_OF_ISSUE = "date_of_issue"
    DATE_OF_EXPIRY = "date_of_expiry"
    IS_SPECIMEN = "is_specimen"
    DETAILS = "details"


class DocumentField(BaseModel):
    """Provenance of one field: where its value came from and which MRZ checks vouch for it."""

    value: str | None = Field(default=None, description="The field's value")
    source: FieldSource
    checks: list[str] = Field(default_factory=list, description="Names of the MRZ checks covering the value")
    is_valid: bool | None = Field(default=None, description="Every covering check passed; None when none covers it")
    other_value: str | None = Field(
        default=None, description="The value the other source read when the two disagree (MRZ vs printed)"
    )
    box: BoundingBox | None = Field(
        default=None, description="Where the value is printed on the page, normalized to the page shown upright"
    )


class IdentityDocumentFields(BaseModel):
    """The fields a document states; shared by create, read and correct."""

    document_type: IdentityDocumentType = Field(default=IdentityDocumentType.OTHER)
    issuing_country: str | None = Field(default=None, description="ICAO code (ISO 3166 alpha-3 plus ICAO extras)")
    issuing_authority: str | None = Field(default=None, description="Authority that issued the document, as printed")
    document_number: str | None = Field(default=None, description="Document number (also stored as a selector)")
    personal_number: str | None = Field(
        default=None, description="Personal or national number, when the document has one"
    )
    surname: str | None = Field(default=None, description="Latin, as printed")
    given_names: str | None = Field(default=None, description="Latin, as printed")
    surname_native: str | None = Field(default=None, description="Non-Latin script, when printed")
    given_names_native: str | None = Field(default=None, description="Given names in the native script, when printed")
    native_script: str | None = Field(default=None, description="ISO 15924 code of the native name")
    surname_mrz: str | None = Field(default=None, description="The MRZ's spelling (ICAO transliteration)")
    given_names_mrz: str | None = Field(default=None, description="The MRZ's spelling of the given names")
    nationality: str | None = Field(default=None, description="Holder's nationality (ICAO code)")
    date_of_birth: date | None = Field(default=None, description="Only when the whole date is known")
    sex: DocumentSex | None = Field(default=None)
    place_of_birth: str | None = Field(default=None, description="Place of birth, as printed")
    date_of_issue: date | None = Field(default=None, description="Date of issue")
    date_of_expiry: date | None = Field(default=None, description="Date of expiry")
    is_specimen: bool = Field(default=False, description="Marked SPECIMEN or similar: never creates a person")
    details: dict[str, str] = Field(default_factory=dict, description="Type-specific fields (address, visa entries …)")

    model_config = {
        "json_schema_extra": {
            "example": {
                "document_type": "passport",
                "issuing_country": "UTO",
                "issuing_authority": "Utopia Passport Office",
                "document_number": "L898902C3",
                "personal_number": "ZE184226B",
                "surname": "ERIKSSON",
                "given_names": "ANNA MARIA",
                "surname_native": None,
                "given_names_native": None,
                "native_script": None,
                "surname_mrz": "ERIKSSON",
                "given_names_mrz": "ANNA MARIA",
                "nationality": "UTO",
                "date_of_birth": "1974-08-12",
                "sex": "female",
                "place_of_birth": "ZENITH",
                "date_of_issue": "2007-04-16",
                "date_of_expiry": "2012-04-15",
                "is_specimen": True,
                "details": {"passport_type": "P"},
            },
        },
    }


class IdentityDocumentCreate(IdentityDocumentFields):
    """A document as a pipeline step read it."""

    dataset_ids: list[str] = Field(default_factory=list, description="Every dataset holding the image or PDF")
    sha256: str = Field(description="Content hash of the image or PDF it was read from")
    page_number: int = Field(default=1, description="PDF page; 1 for an image")
    bounding_box: dict | None = Field(default=None, description="Where the document sits in the image, if known")
    mrz_format: MrzFormat | None = Field(default=None)
    mrz: str | None = Field(default=None, description="MRZ lines as read, after repair")
    is_mrz_valid: bool | None = Field(default=None, description="Every MRZ check passed; None without an MRZ")
    is_name_truncated: bool = Field(default=False, description="The MRZ ran out of room and cut the name short")
    mrz_checks: list[MrzCheck] = Field(default_factory=list)
    mrz_repairs: list[MrzRepair] = Field(default_factory=list)
    fields: dict[DocumentFieldName, DocumentField] = Field(
        default_factory=dict, description="Each field's provenance, by field name"
    )
    model: str | None = Field(default=None, description="The model that read the printed zone")
    face_id: str | None = Field(default=None, description="The portrait face detected on the document")
    person_id: str | None = Field(default=None, description="Person the document was resolved to")


class IdentityDocument(IdentityDocumentCreate):
    """A stored document with its review state."""

    id: str = Field(description="Unique identifier")
    is_corrected: bool = Field(default=False, description="An analyst corrected at least one field")
    corrected_by: str | None = Field(default=None, description="Who last corrected it")
    date_corrected: datetime | None = Field(default=None, description="When it was last corrected")
    date_rejected: datetime | None = Field(default=None, description="An analyst said it is not an identity document")
    rejected_by: str | None = Field(default=None, description="Who marked it not an identity document")
    date_created: datetime = Field(description="When the record was created")
    date_updated: datetime = Field(description="When the record was last changed")


class IdentityDocumentCorrection(BaseModel):
    """An analyst's edit: only the fields sent change, and each becomes `source: user`."""

    fields: IdentityDocumentFields
    changed: list[DocumentFieldName] = Field(description="The fields the analyst edited")
    mrz: str | None = Field(default=None, description="Corrected MRZ lines, re-parsed and re-checked; empty clears it")
    boxes: dict[DocumentFieldName, BoundingBox | None] = Field(
        default_factory=dict,
        description="Boxes drawn around fields on the page (None removes one); each field sent becomes the analyst's",
    )


class MrzCheckRequest(BaseModel):
    """MRZ text as an analyst edits it, and the field values to test against its check digits."""

    mrz: str = Field(description="The MRZ lines, one per line")
    fields: IdentityDocumentFields | None = Field(default=None)


class MrzCheckResult(BaseModel):
    """A parsed MRZ: every check and repair, the values it states, and each given field against its check digit."""

    mrz: str | None = Field(default=None, description="The lines as parsed (look-alike characters repaired)")
    mrz_format: MrzFormat | None = Field(default=None)
    is_mrz_valid: bool | None = Field(default=None)
    is_name_truncated: bool = Field(default=False, description="The MRZ ran out of room and cut the name short")
    mrz_checks: list[MrzCheck] = Field(default_factory=list)
    mrz_repairs: list[MrzRepair] = Field(default_factory=list)
    values: dict[DocumentFieldName, str] = Field(default_factory=dict, description="What the MRZ states, by field")
    field_checks: dict[DocumentFieldName, MrzCheck] = Field(
        default_factory=dict,
        description="Each given field's value against the MRZ's printed check digit (`computed` from the field)",
    )
    error: str | None = Field(default=None, description="Why the text is not a readable MRZ")


class IdentityDocumentPublic(IdentityDocument):
    """A document as the review list shows it: where it was found and whom it names."""

    file_id: str | None = Field(default=None, description="A file holding the image or PDF (one of its copies)")
    file_path: str | None = Field(default=None, description="Path of a file the document was read from")
    person_name: str | None = Field(default=None, description="Display name of the person it resolved to")
    page_turn: int = Field(
        default=0, description="Counter-clockwise quarter turn (degrees) that shows the page upright, from its portrait"
    )


class IdentityDocumentListParams(BaseModel):
    """Filters for the review list."""

    dataset_ids: list[str] | None = Field(default=None)
    person_id: str | None = Field(default=None, description="Person the document was resolved to")
    sha256: str | None = Field(default=None, description="Documents on this content (a file's bytes)")
    document_type: IdentityDocumentType | None = Field(default=None)
    is_rejected: bool = Field(default=False, description="Rejected documents instead of the rest")
    limit: int = Field(default=100, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class IdentityDocumentPage(BaseModel):
    """One page of the review list."""

    items: list[IdentityDocumentPublic]
    total: int


CONFLICT_FIELDS: tuple[DocumentFieldName, ...] = (
    DocumentFieldName.DATE_OF_BIRTH,
    DocumentFieldName.SEX,
    DocumentFieldName.PLACE_OF_BIRTH,
)
"""Fields a person's documents must agree on: one-value attributes, as "From the data" on the person page flags them."""


class DocumentConflict(BaseModel):
    """A person whose identity documents disagree on a value only one can be right about."""

    person_id: str
    person_name: str | None = None
    fields: list[DocumentFieldName] = Field(description="The CONFLICT_FIELDS the documents disagree on")
    documents: list[IdentityDocumentPublic]
    portrait_similarity: float | None = Field(
        default=None, description="Lowest cosine similarity between two of the documents' portraits"
    )
    is_same_face: bool | None = Field(
        default=None,
        description="The portraits show one face (a misread or typo); False means two people may have been merged",
    )
