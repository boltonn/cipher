from cipher.orchestration.read_identity_documents import box_fields
from cipher.schemas._base.detection import BoundingBox
from cipher.schemas.content.layout import TextLine
from cipher.schemas.identity.identity_document import DocumentField, DocumentFieldName, FieldSource


def _line(text: str, top: float) -> TextLine:
    return TextLine(text=text, box=BoundingBox(xmin=0.1, ymin=top, xmax=0.6, ymax=top + 0.05))


LINES = [
    _line("Surname / Nom", 0.10),
    _line("WEXLEY", 0.15),
    _line("Date of birth 07 MAR/MARS 1981", 0.30),
    _line("Place of birth  SPRINGFIELD", 0.40),
    _line("P<UTOWEXLEY<<GREG<<<<<<<<<<<<<<<<<<<<<<<<<<", 0.85),
]


def _field(value: str) -> DocumentField:
    return DocumentField(value=value, source=FieldSource.LLM)


def test_values_are_boxed_on_the_tightest_printed_line():
    boxed = box_fields(
        {
            DocumentFieldName.SURNAME: _field("Wexley"),
            DocumentFieldName.DATE_OF_BIRTH: _field("1981-03-07"),
            DocumentFieldName.PLACE_OF_BIRTH: _field("Springfield"),
        },
        lines=LINES,
    )
    assert boxed[DocumentFieldName.SURNAME].box == LINES[1].box
    assert boxed[DocumentFieldName.DATE_OF_BIRTH].box == LINES[2].box
    assert boxed[DocumentFieldName.PLACE_OF_BIRTH].box == LINES[3].box


def test_numeric_dates_short_values_and_mrz_fields():
    lines = [_line("12.11.1990", 0.2), *LINES]
    boxed = box_fields(
        {
            DocumentFieldName.DATE_OF_EXPIRY: _field("1990-11-12"),
            DocumentFieldName.SEX: _field("M"),
            DocumentFieldName.SURNAME_MRZ: _field("WEXLEY"),
            DocumentFieldName.GIVEN_NAMES: _field("Greg"),
        },
        lines=lines,
    )
    assert boxed[DocumentFieldName.DATE_OF_EXPIRY].box == lines[0].box
    assert boxed[DocumentFieldName.SEX].box is None
    assert boxed[DocumentFieldName.SURNAME_MRZ].box is None
    assert boxed[DocumentFieldName.GIVEN_NAMES].box is None  # only on the MRZ line


def test_a_value_split_across_one_row_is_boxed_whole():
    lines = [
        TextLine(text="07 MAR", box=BoundingBox(xmin=0.34, ymin=0.53, xmax=0.45, ymax=0.57)),
        TextLine(text="1981", box=BoundingBox(xmin=0.47, ymin=0.53, xmax=0.53, ymax=0.57)),
        TextLine(text="Place of birth", box=BoundingBox(xmin=0.34, ymin=0.62, xmax=0.5, ymax=0.65)),
    ]
    boxed = box_fields({DocumentFieldName.DATE_OF_BIRTH: _field("1981-03-07")}, lines=lines)
    assert boxed[DocumentFieldName.DATE_OF_BIRTH].box == BoundingBox(xmin=0.34, ymin=0.53, xmax=0.53, ymax=0.57)
