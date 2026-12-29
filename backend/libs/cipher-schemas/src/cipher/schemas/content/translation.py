"""Machine translation of file text into English, stored once per piece of text.

A file's text is translated as segments: block-level pieces (a paragraph, a table, a
diagram label) cut at paragraph breaks. A segment's translation is stored under the hash
of its normalized text, so text repeated across files and datasets (quoted replies,
footers, disclaimers) is translated once, and an analyst's correction applies everywhere
that text appears. A translated chunk or file is never stored: it is rebuilt from its
segments.
"""

import hashlib
import re
from datetime import datetime

from pydantic import Field, computed_field

from cipher.schemas._base.base import BaseModel, StrEnum

DEFAULT_TARGET_LANGUAGE = "en"


class LanguageDetector(StrEnum):
    """Which model `cipher detect-language` and translation read a text's language with.

    `fasttext` (default) is fastText lid.176 kept to a fixed set of languages, unknown below 0.5 confidence:
    on CIPHER chunks 0.3% of English or textless chunks came out as another language, against 5% for lingua,
    and it is several times faster per core. `lingua` is the n-gram detector used before.
    """

    FASTTEXT = "fasttext"
    LINGUA = "lingua"


class TranslationIssue(StrEnum):
    """An automatic check a translation still failed after its retry. None: it passed them all."""

    FORMATTING_LOST = "formatting_lost"
    """Inline formatting tags, table rows or line structure did not survive."""
    TOO_SHORT = "too_short"
    """Much shorter than the source: sentences were likely skipped."""
    TOO_LONG = "too_long"
    """Much longer than the source: the model looped or added commentary."""
    IDENTIFIER_CHANGED = "identifier_changed"
    """A URL, address, phone number or code did not come back character for character."""
    WRONG_LANGUAGE = "wrong_language"
    """The output is not in the target language."""


_WHITESPACE = re.compile(r"\s+")


def normalize_segment(text: str) -> str:
    """The form a segment is keyed by: whitespace runs folded to one space, ends trimmed."""
    return _WHITESPACE.sub(" ", text).strip()


def translation_id(text: str, *, target_language: str = DEFAULT_TARGET_LANGUAGE) -> str:
    """Content key of a segment's translation into `target_language`."""
    return hashlib.sha256(f"{target_language}:{normalize_segment(text)}".encode()).hexdigest()


class Translation(BaseModel):
    """One segment's translation, shared by every file that contains the same text."""

    id: str = Field(description="`translation_id` of the source text and target language")
    source_language: str | None = Field(default=None, description="ISO 639-1 of the source; None when unknown")
    target_language: str = Field(default=DEFAULT_TARGET_LANGUAGE, description="ISO 639-1 language translated into")
    text_translated: str = Field(description="The translation shown to analysts (the correction when there is one)")
    text_machine: str | None = Field(
        default=None, description="The model's output, kept when an analyst corrects `text_translated`"
    )
    model: str = Field(description="Model that produced `text_machine` / `text_translated`")
    issues: list[TranslationIssue] = Field(default_factory=list)
    is_corrected: bool = Field(default=False, description="An analyst edited the translation")
    corrected_by: str | None = Field(default=None, description="User who corrected it")
    date_created: datetime | None = Field(default=None, description="When the translation was made")
    date_corrected: datetime | None = Field(default=None, description="When an analyst last corrected it")


class TranslatedSegment(BaseModel):
    """A segment of a chunk or file with its place in the source text and its translation, if any."""

    start_offset: int = Field(description="Start in the file's extracted text (`ExtractedText.content`)")
    end_offset: int
    text: str
    language: str | None = Field(default=None, description="Detected ISO 639-1 language of the segment")
    needs_translation: bool = Field(default=False, description="Not in the target language")
    translation: Translation | None = Field(
        default=None, description="None for text already in the target language, or not translated yet"
    )


class ChunkTranslation(BaseModel):
    """A search hit's text in the target language, segment by segment."""

    chunk_id: str
    language: str | None = Field(default=None, description="The chunk's detected language")
    text_translated: str = Field(
        description="The chunk's paragraphs, whole (a hit may start or end mid-paragraph), with every translated "
        "segment replaced"
    )
    segments: list[TranslatedSegment]


class FileTranslation(BaseModel):
    """A file's extracted text in the target language (`/files/{id}/translation`)."""

    file_id: str
    target_language: str = Field(default=DEFAULT_TARGET_LANGUAGE, description="ISO 639-1 language translated into")
    text_translated: str = Field(description="The extracted text with every translated segment replaced")
    segments: list[TranslatedSegment]

    model_config = {
        "json_schema_extra": {
            "example": {
                "file_id": "f60c3e8d-72a9-4b15-8d4f-a91b05e7c263",
                "target_language": "en",
                "text_translated": "Note: the delivery is delayed until Friday.",
                "segments": [
                    {
                        "start_offset": 0,
                        "end_offset": 45,
                        "text": "Nota: la entrega se retrasa hasta el viernes.",
                        "language": "es",
                        "needs_translation": True,
                        "translation": {
                            "id": "77be0f3adae4329f0343ca4b180fdb6074590aabefaeb11aa3b53f584dcb9377",
                            "source_language": "es",
                            "target_language": "en",
                            "text_translated": "Note: the delivery is delayed until Friday.",
                            "text_machine": None,
                            "model": "google/gemma-4-E4B-it",
                            "issues": [],
                            "is_corrected": False,
                            "corrected_by": None,
                            "date_created": "2026-05-15T08:30:00Z",
                            "date_corrected": None,
                        },
                    }
                ],
            },
        },
    }

    @computed_field
    @property
    def missing_count(self) -> int:
        """Segments that need translating but have no translation yet."""
        return sum(segment.translation is None and segment.needs_translation for segment in self.segments)


class FilePage(BaseModel):
    """Which page of a PDF a passage is on (`/files/{id}/translation/page`): where its English view opens."""

    page: int = Field(ge=1, description="1-indexed page")
    page_count: int = Field(ge=1)


class ChunkTranslationRequest(BaseModel):
    """Translate search hits (`POST /chunks/translate`)."""

    chunk_ids: list[str] = Field(min_length=1, max_length=100)
    target_language: str = Field(default=DEFAULT_TARGET_LANGUAGE, description="ISO 639-1 language translated into")


class TranslationReviewItem(BaseModel):
    """A translation that failed a check, with its source text, for the review list."""

    text_source: str = Field(description="The segment's original text")
    chunk_count: int = Field(
        default=0, description="Search chunks that hold this passage (all fixed by one correction)"
    )
    translation: Translation


class TranslationReviewPage(BaseModel):
    """A page of the review list (`GET /datasets/{id}/translations/review`), most repeated first."""

    total: int
    page: int
    limit: int
    data: list[TranslationReviewItem]


class TranslationCorrection(BaseModel):
    """An analyst's fix for one translation (`PUT /translations/{id}`)."""

    text_translated: str = Field(
        min_length=1, description="The translation shown to analysts (the correction when there is one)"
    )


class TranslatedEmailBody(BaseModel):
    """An email's rendered body in the target language (`POST /files/{id}/translation/email`)."""

    file_id: str
    html: str | None = Field(default=None, description="The HTML body, translated block by block; None without one")
