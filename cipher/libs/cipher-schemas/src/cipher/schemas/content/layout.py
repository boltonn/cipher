"""A file read as text blocks that remember where they sit, so changed text can be written back in place.

pyparse's `layout` reads a file into `Segment`s (a paragraph, a table cell, a header line); each
carries an anchor its format's writer understands. Inline formatting inside a segment travels as
`<sN>…</sN>` tags around the formatted words, so a translation can keep bold, italics and links.
Used by translation; the same read/write serves anything that rewrites a file's text in place.
"""

from pydantic import Field

from cipher.schemas._base.base import BaseModel


class SegmentAnchor(BaseModel):
    """Where a segment sits in its file, in the terms of that format's writer."""

    path: str = Field(description="Format-specific locator, e.g. `word/document.xml#p17` or a DOM path")
    page: int | None = Field(default=None, description="1-based page, for paged formats")
    bbox: tuple[float, float, float, float] | None = Field(
        default=None, description="(x0, y0, x1, y1) on the page in points, top-left origin"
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
