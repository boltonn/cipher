import hashlib
from datetime import datetime
from typing import Any, Final

from pydantic import Field

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas.content.document import DocumentMetadata
from cipher.schemas.content.email import EmailMetadata
from cipher.schemas.content.layout import PageBlock


class ExtractionContentFormat(StrEnum):
    MARKDOWN = "markdown"
    PLAIN = "plain"


class TextExtractor(StrEnum):
    """Which library produced this extraction.

    Configurable per filetype group, not fixed (e.g. kreuzberg for
    `document`, pyparse for `email` by default).
    """

    KREUZBERG = "kreuzberg"
    PYPARSE = "pyparse"
    PYOCR = "pyocr"


class OcrEngine(StrEnum):
    """Which OCR model `cipher ocr` reads pages with (see docs/running-analytics.md, "OCR").

    `indra` (default) is Datalab's Indra OCR, run in-process on CPU with no server; it also reports where
    each text block sits (`ExtractedText.layout`). `jina` is jina-ocr-v1 on the GPU (pyvllm's `ocr` vLLM
    server): slightly more accurate (1.6% vs 3.2% character errors on Russian print), text only.
    """

    JINA = "jina"
    INDRA = "indra"


class PrechunkedSpan(BaseModel):
    """A chunk boundary computed by the extractor's own chunker.

    Populated only when the configured chunker for this file was the
    extractor's built-in one (currently only kreuzberg supports this) --
    lets the embedding stage skip splitting entirely for these rows. Fields
    beyond offsets/heading_path mirror xberg's `ChunkMetadata` directly.
    """

    content: str
    start_offset: int
    end_offset: int
    heading_path: list[str] | None = None
    token_count: int | None = Field(
        default=None, description="Token count from xberg's tokenizer-aware sizing, if used"
    )
    first_page: int | None = Field(default=None, description="First page this chunk spans")
    last_page: int | None = Field(default=None, description="Last page this chunk spans")


TEXT_METADATA_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "quoted_blocks",
        "ocr_pages",
        "ocr_model",
        "image_pages",
        "page_count",
        "tables",
        "document_structure",
        "detected_language",
    }
)
"""Metadata derived from the text itself, stored once on `extracted_text`; the rest is the copy's (`file.metadata`)."""

TEXT_COLUMNS: Final[dict[str, str]] = {
    "detected_language": "language",
    "ocr_pages": "ocr_pages",
    "ocr_model": "ocr_model",
    "page_count": "page_count",
    "image_pages": "image_pages",
}
"""Text metadata kept as `extracted_text` columns (metadata key -> column); the other text fields stay JSON."""


def text_id_for(content: str) -> str:
    """A new text's id: the sha256 of its content when first stored (kept when the text is later corrected)."""
    return hashlib.sha256(content.encode()).hexdigest()


def split_metadata(metadata: dict[str, Any] | None) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """`(text_metadata, copy_metadata)`: the text's JSON fields and the copy's (`TEXT_COLUMNS` are in neither)."""
    if metadata is None:
        return None, None
    text_metadata = {
        key: value for key, value in metadata.items() if key in TEXT_METADATA_FIELDS and key not in TEXT_COLUMNS
    }
    copy_metadata = {key: value for key, value in metadata.items() if key not in TEXT_METADATA_FIELDS}
    return text_metadata or None, copy_metadata


class ExtractedTextBase(BaseModel):
    """A file's extracted text, as seen through that file (the copy).

    The text itself is stored once however many files hold it (`ExtractedText.id`, the text id); every
    analytic reading only the text runs once per text. `metadata` merges the copy's own fields (email
    headers, document properties, on `file.metadata`) with those derived from the text
    (`TEXT_METADATA_FIELDS`) -- a `DocumentMetadata` or `EmailMetadata` instance, never a loose dict.
    """

    file_id: str = Field(description="The copy: the file this text is read through (or was extracted from)")
    content: str
    content_format: ExtractionContentFormat = ExtractionContentFormat.PLAIN
    extractor: TextExtractor
    metadata: DocumentMetadata | EmailMetadata | None = None
    prechunked: list[PrechunkedSpan] | None = Field(
        default=None,
        description="Pre-computed chunk boundaries; only set when the extractor's own chunker was used",
    )
    is_content_corrected: bool = Field(
        default=False, description="An analyst corrected the text itself; pipelines no longer overwrite it"
    )
    content_corrected_by: str | None = Field(default=None, description="User who last corrected the text")
    corrected_ranges: list[tuple[int, int]] | None = Field(
        default=None, description="`[start, end)` stretches of `content` a person wrote (zero-width: a deletion)"
    )
    layout: list[PageBlock] | None = Field(
        default=None,
        description="Text blocks with their boxes on OCR'd pages (pages with a text layer get theirs from the file)",
    )

    def source_tags(self) -> list[str]:
        """Tags that came with the data -- an email client's inbox categories; documents have none yet."""
        if isinstance(self.metadata, EmailMetadata):
            return [category.value for category in self.metadata.client_categories()]
        return []

    def message_states(self) -> list[str]:
        """A message's states as its source recorded them; empty for documents."""
        if isinstance(self.metadata, EmailMetadata):
            return [state.value for state in self.metadata.message_states()]
        return []


class ExtractedTextCreate(ExtractedTextBase):
    """Schema for creating/upserting an extraction result."""

    pass


class ExtractedText(ExtractedTextBase):
    """ExtractedText model for API responses."""

    id: str = Field(description="The text id: sha256 of the content when first stored, shared by every copy")
    dataset_ids: list[str] = Field(default_factory=list, description="Every dataset holding a copy of the text")
    date_created: datetime = Field(description="When the record was created")
    date_last_updated: datetime = Field(description="When the record was last changed")
    is_mentions_corrected: bool = Field(
        default=False, description="An analyst drew, relabelled, or deleted a mention in this text"
    )
    mentions_reviewed_by: str | None = Field(default=None, description="User who last corrected its mentions")
    date_mentions_checked: datetime | None = Field(
        default=None, description="When an analyst marked every mention in the text right"
    )

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "9f2c4e1ab7d35e08c6f1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f7",
                "dataset_ids": ["123e4567-e89b-12d3-a456-426614174002"],
                "file_id": "123e4567-e89b-12d3-a456-426614174001",
                "content": "# Report\n\nQuarterly summary...",
                "content_format": "markdown",
                "extractor": "kreuzberg",
                "metadata": {"filename": "report.pdf", "page_count": 4, "detected_language": "en"},
                "date_created": "2024-01-01T12:00:00Z",
                "date_last_updated": "2024-01-01T12:00:00Z",
            }
        },
    }
