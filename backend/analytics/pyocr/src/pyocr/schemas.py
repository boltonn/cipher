from pydantic import BaseModel, Field

from cipher.schemas.content.document import ExtractedTableInfo
from cipher.schemas.content.layout import PageBlock


class OcrPage(BaseModel):
    page_number: int = Field(description="1-indexed page (PDF page or image frame)")
    markdown: str = Field(description="Transcribed page text as markdown; empty when the page has no text")
    tables: list[ExtractedTableInfo] = Field(default_factory=list, description="Tables, also inlined as pipe tables")
    blocks: list[PageBlock] = Field(
        default_factory=list, description="Text blocks with their boxes, from engines that report positions (Indra)"
    )
    is_truncated: bool = Field(
        default=False,
        description="The model looped on a repeated phrase; the repeats were cut and the page may be incomplete",
    )


class OcrRequest(BaseModel):
    """Options for one OCR call over a PDF or image."""

    pages: list[int] | None = Field(default=None, description="1-indexed pages to OCR; None means every page")
    scanned_only: bool = Field(
        default=False, description="PDFs only: restrict to pages with no usable text layer (image-based pages)"
    )


class OcrResponse(BaseModel):
    model: str
    page_count: int = Field(description="Total pages/frames in the source, OCR'd or not")
    pages: list[OcrPage] = Field(default_factory=list, description="Only the pages that were OCR'd")
