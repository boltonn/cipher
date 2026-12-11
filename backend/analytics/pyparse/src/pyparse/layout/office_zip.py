"""PowerPoint and Excel: text read from and written back into the package's XML parts, nothing else touched.

The file is edited as the zip it is: only the parts holding text are parsed and rewritten (lxml),
so charts, images, formulas and styles stay byte for byte.

- `pptx`: every paragraph of every slide and its speaker notes (`slide3#p5`, `notes3#p0`). A text box
  whose text changed is set to shrink text on overflow, since English can run longer.
- `xlsx`: every shared string (`sharedStrings#si12`), the text cells point to; numbers, dates and
  formulas are not strings and stay as they are. Sheet names are left alone (formulas refer to them).
"""

import re
import zipfile
from collections.abc import Iterator
from io import BytesIO

from lxml import etree

from cipher.schemas.content.layout import DocumentLayout, Segment, SegmentAnchor
from pyparse.layout.runs import DRAWING, SHEET, Markup, rewrite, tagged_text, text_runs

_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_SLIDE = re.compile(r"ppt/slides/slide(\d+)\.xml$")
_NOTES = re.compile(r"ppt/notesSlides/notesSlide(\d+)\.xml$")
_SHARED_STRINGS = "xl/sharedStrings.xml"


def _parts(names: list[str], filetype: str) -> Iterator[tuple[str, str]]:
    """(part name in the zip, segment path prefix), slides in slide order."""
    if filetype == "xlsx":
        if _SHARED_STRINGS in names:
            yield _SHARED_STRINGS, "sharedStrings#si"
        return
    for pattern, prefix in ((_SLIDE, "slide"), (_NOTES, "notes")):
        matches = sorted((int(m.group(1)), name) for name in names if (m := pattern.match(name)))
        yield from ((name, f"{prefix}{number}#p") for number, name in matches)


def _paragraphs(root: etree._Element, filetype: str) -> list[etree._Element]:
    return list(root.iter(f"{_S}si" if filetype == "xlsx" else f"{_A}p"))


def _markup(filetype: str) -> Markup:
    return SHEET if filetype == "xlsx" else DRAWING


def _text(paragraph: etree._Element, filetype: str) -> str:
    markup = _markup(filetype)
    runs = text_runs(paragraph, markup)
    if runs:
        return tagged_text(runs, markup)
    plain = paragraph.find(markup.text)  # a shared string without runs: <si><t>...</t></si>
    return plain.text or "" if plain is not None else ""


def read_office_zip(data: bytes, *, filetype: str) -> DocumentLayout:
    """Every non-empty paragraph (pptx) or shared string (xlsx) as a segment, in reading order."""
    segments = []
    with zipfile.ZipFile(BytesIO(data)) as package:
        for name, prefix in _parts(package.namelist(), filetype):
            root = etree.fromstring(package.read(name))
            for number, paragraph in enumerate(_paragraphs(root, filetype)):
                text = _text(paragraph, filetype)
                if text.strip():
                    path = f"{prefix}{number}"
                    segments.append(Segment(id=path, text=text, anchor=SegmentAnchor(path=path)))
    return DocumentLayout(filetype=filetype, segments=segments)


def _shrink_on_overflow(paragraph: etree._Element) -> None:
    body = paragraph.getparent()
    properties = body.find(f"{_A}bodyPr") if body is not None else None
    if properties is None or properties.find(f"{_A}spAutoFit") is not None:
        return
    for fit in properties.findall(f"{_A}noAutofit"):
        properties.remove(fit)
    if properties.find(f"{_A}normAutofit") is None:
        properties.append(etree.Element(f"{_A}normAutofit"))


def _write_paragraph(paragraph: etree._Element, text: str, filetype: str) -> None:
    markup = _markup(filetype)
    if text_runs(paragraph, markup):
        rewrite(paragraph, text, markup)
    elif (plain := paragraph.find(markup.text)) is not None:
        plain.text = re.sub(r"</?s\d+>", "", text)
        plain.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    if filetype == "pptx":
        _shrink_on_overflow(paragraph)


def write_office_zip(data: bytes, replacements: dict[str, str], *, filetype: str) -> bytes:
    """The package with each segment id's text replaced; parts without a replacement are copied as they are."""
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as package, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as rewritten:
        changed: dict[str, bytes] = {}
        for name, prefix in _parts(package.namelist(), filetype):
            root = etree.fromstring(package.read(name))
            touched = False
            for number, paragraph in enumerate(_paragraphs(root, filetype)):
                if (text := replacements.get(f"{prefix}{number}")) is not None:
                    _write_paragraph(paragraph, text, filetype)
                    touched = True
            if touched:
                changed[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        for item in package.infolist():
            rewritten.writestr(item, changed.get(item.filename, package.read(item.filename)))
    return out.getvalue()
