"""A file read as text blocks that remember where they sit, so changed text can be written back in place.

pyparse's `layout` reads a file into `Segment`s (a paragraph, a table cell, a header line); each
carries an anchor its format's writer understands. Inline formatting inside a segment travels as
`<sN>…</sN>` tags around the formatted words, so a translation can keep bold, italics and links.
Used by translation; the same read/write serves anything that rewrites a file's text in place.
"""

from pydantic import Field

from cipher.schemas._base.base import BaseModel
from cipher.schemas._base.detection import BoundingBox


class SegmentAnchor(BaseModel):
    """Where a segment sits in its file, in the terms of that format's writer."""

    path: str = Field(description="Format-specific locator, e.g. `word/document.xml#p17` or a DOM path")
    page: int | None = Field(default=None, description="1-based page, for paged formats")
    bbox: tuple[float, float, float, float] | None = Field(
        default=None, description="(x0, y0, x1, y1) on the page in points (pixels for an image), top-left origin"
    )


class Segment(BaseModel):
    """One block of a file's text with its anchor."""

    id: str = Field(description="Stable within the file")
    text: str = Field(description="The block's text; formatted runs wrapped in `<sN>…</sN>`")
    anchor: SegmentAnchor


class DocumentLayout(BaseModel):
    """A file's text blocks in reading order."""

    filetype: str
    segments: list[Segment] = Field(default_factory=list)


PAGE_BLOCK_LABELS = (
    "Text",
    "Section-Header",
    "Page-Header",
    "Page-Footer",
    "List-Group",
    "Table",
    "Caption",
    "Footnote",
    "Table-Of-Contents",
    "Form",
)
"""The block types the OCR engine (Indra) labels a page's regions with; an analyst relabels a block with one."""


class TextLine(BaseModel):
    """One line of text read from a page image, with its box."""

    text: str = Field(description="The line's text as read")
    box: BoundingBox = Field(description="Normalized to the page (0-1, top-left origin)")


class PageBlock(BaseModel):
    """A block of text where OCR found it on a page: a paragraph, heading, list, or a diagram label group.

    Stored on the file's extracted text (`ExtractedText.layout`) so the page can be shown with its text
    regions, a translation drawn in place, and an analyst can fix a block's text or box.
    """

    page: int = Field(description="1-indexed page (PDF page or image frame)")
    label: str = Field(default="Text", description="The OCR engine's block type, e.g. Text, Section-Header, Table")
    text: str = Field(description="The block's text as read, lines joined with newlines")
    box: BoundingBox = Field(description="Normalized to the page (0-1, top-left origin)")
    lines: list[TextLine] = Field(default_factory=list, description="The block's lines in reading order")
    start_offset: int | None = Field(
        default=None, description="Where the block's text starts in `ExtractedText.content`; None when not found"
    )
    end_offset: int | None = Field(default=None, description="Where the block's text ends in the file's extracted text")
    is_corrected: bool = Field(default=False, description="An analyst changed this block's text or box")

    model_config = {
        "json_schema_extra": {
            "example": {
                "page": 1,
                "label": "Section-Header",
                "text": "DELIVERY NOTE",
                "box": {"xmin": 0.12, "ymin": 0.08, "xmax": 0.47, "ymax": 0.12},
                "lines": [{"text": "DELIVERY NOTE", "box": {"xmin": 0.12, "ymin": 0.08, "xmax": 0.47, "ymax": 0.12}}],
                "start_offset": 0,
                "end_offset": 13,
                "is_corrected": False,
            },
        },
    }
