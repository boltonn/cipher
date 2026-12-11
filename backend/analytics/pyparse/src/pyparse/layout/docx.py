"""Word documents: every paragraph (body, tables, headers, footers) as a segment, written back in place.

Formatting is carried as `<sN>` groups and rebuilt on write (`pyparse.layout.runs`), so bold,
italics, fonts and colours survive a translation that reorders words.
"""

from collections import Counter
from collections.abc import Iterator
from io import BytesIO

from docx import Document
from docx.oxml.ns import qn

from cipher.schemas.content.layout import DocumentLayout, Segment, SegmentAnchor
from pyparse.layout.runs import WORD, rewrite, tagged_text, text_runs


def _paragraph_elements(document) -> Iterator[tuple[str, object]]:  # noqa: ANN001 -- docx.Document
    """(part name, w:p element) for every paragraph, body first, in document order (table cells included)."""
    yield from (("document", p) for p in document.element.body.iter(qn("w:p")))
    for index, section in enumerate(document.sections):
        for kind, part in (("header", section.header), ("footer", section.footer)):
            if not part.is_linked_to_previous:
                yield from ((f"{kind}{index}", p) for p in part._element.iter(qn("w:p")))


def read_docx(data: bytes) -> DocumentLayout:
    """Every non-empty paragraph of a .docx as a segment, anchored by part and paragraph number."""
    document = Document(BytesIO(data))
    segments, counters = [], Counter()
    for part, paragraph in _paragraph_elements(document):
        number = counters[part]
        counters[part] += 1
        text = tagged_text(text_runs(paragraph, WORD), WORD)
        if text.strip():
            path = f"{part}#p{number}"
            segments.append(Segment(id=path, text=text, anchor=SegmentAnchor(path=path)))
    return DocumentLayout(filetype="docx", segments=segments)


def write_docx(data: bytes, replacements: dict[str, str]) -> bytes:
    """The .docx with each segment id's paragraph text replaced; everything else is untouched."""
    document = Document(BytesIO(data))
    counters = Counter()
    for part, paragraph in _paragraph_elements(document):
        path = f"{part}#p{counters[part]}"
        counters[part] += 1
        if path in replacements:
            rewrite(paragraph, replacements[path], WORD)
    out = BytesIO()
    document.save(out)
    return out.getvalue()
