from datetime import datetime
from typing import Literal

from pydantic import Field

from cipher.schemas._base.base import BaseModel, StrEnum

# `action`: a proposed change the analyst reviews and confirms on the linked page.
CitationKind = Literal["document", "email", "file", "image", "event", "person", "dataset", "entity", "action"]


class CitationCopy(BaseModel):
    """One file holding a cited passage: the same text can be in several emails or documents."""

    file_id: str
    display_name: str = Field(description="Email subject or document title, else the filename")
    dataset_name: str | None = Field(default=None)
    date: datetime | None = Field(default=None, description="When sent / authored, else when ingested")


class ChatCitation(BaseModel):
    """A source the chat agent grounded its answer in.

    One shape for every kind of source a tool can cite:

    - `document` / `email` -- a retrieved text passage. Carries `file_id` plus
      `start_offset`/`end_offset` so the frontend opens the file viewer scrolled
      to that span. `page_number`/`heading_path` are document-only.
    - `file` / `image` / `event` -- a file found by metadata, an image, an extracted event;
      `href` to the file page, or the source `file_id` for an event.
    - `person` / `dataset` / `entity` -- a database record. Carries `href`, an
      app-relative route (`/persons/{id}`, `/datasets/{id}`) the frontend
      navigates to. `entity` has no detail page yet, so its `href` is set only
      when the entity bridges to a person record.
    """

    kind: CitationKind = Field(default="document", description="Which family of source this is")
    display_name: str = Field(description="Filename, email subject, person name, or dataset name")
    snippet: str = Field(default="", description="A short excerpt or descriptor for the card")
    score: float = Field(default=0.0, description="Relevance/match score; 0 for non-ranked records")

    # Passage citations (kind in {document, email}).
    chunk_id: str | None = Field(default=None)
    file_id: str | None = Field(default=None)
    filetype_group: Literal["document", "email"] | None = Field(
        default=None, description="Kept for the frontend's document/email icon switch"
    )
    page_number: int | None = Field(default=None, description="Document-only: page this passage came from, if known")
    heading_path: list[str] | None = Field(
        default=None, description="Document-only: section heading hierarchy this passage falls under"
    )
    start_offset: int | None = Field(default=None, description="Start char offset within the file's extracted text")
    end_offset: int | None = Field(default=None, description="End char offset within the file's extracted text")
    sent_from: str | None = Field(default=None, description="Email-only: sender, 'Name <address>'")
    sent_to: list[str] | None = Field(default=None, description="Email-only: to / cc recipients")
    date_sent: datetime | None = Field(default=None, description="Email-only: when it was sent")
    count: int | None = Field(
        default=None, description="For a counted party (search_graph over a period): its email count"
    )
    copies: list[CitationCopy] | None = Field(
        default=None,
        description="Passage citations: every file holding the passage's text that the reader can see, earliest "
        "first (the first is `file_id`); set only when there are several",
    )

    # Record citations (kind in {person, dataset, entity}).
    target_id: str | None = Field(default=None, description="Id of the linked record")
    href: str | None = Field(default=None, description="App-relative route the frontend navigates to, when linkable")


class ChatAutonomy(StrEnum):
    """How often the assistant stops to let the analyst steer."""

    GUIDED = "guided"
    """Checks in before reading through a large result set or proposing many changes."""
    AUTO = "auto"
    """Asks only when the answer would be wrong without the analyst's choice."""


class JudgedSource(BaseModel):
    """A source from an earlier answer the analyst judged."""

    display_name: str
    file_id: str | None = None


class RelevanceJudgments(BaseModel):
    """Which earlier sources the analyst judged relevant to the question or not, sent with the next message."""

    relevant: list[JudgedSource] = Field(default_factory=list, max_length=100)
    not_relevant: list[JudgedSource] = Field(default_factory=list, max_length=100)


class AttachmentReading(BaseModel):
    """What chat reads from an attached file, shown on its chip before the message is sent."""

    name: str = Field(description="The file's name")
    filetype: str = Field(description="Its filetype, as filetyper names it (pdf, docx, eml, xlsx, jpeg, ...)")
    filetype_group: str = Field(description="Its filetype group (document, email, table, image, archive, ...)")
    char_count: int = Field(default=0, description="Characters of text read from it, OCR included")
    chars_up_front: int = Field(description="Characters the model gets with the message; it reads the rest in parts")
    page_count: int | None = Field(default=None, description="Pages (PDF) or frames (multi-page image), when paged")
    scanned_page_count: int = Field(default=0, description="Pages that are pictures of text, read by OCR")
    is_readable: bool = Field(default=True, description="False when no text or picture could be read from it")
    is_dataset_sized: bool = Field(
        default=False, description="Too long to read well in a chat: better added as a dataset"
    )
    note: str | None = Field(default=None, description="Why something wasn't read (unreadable file, OCR unavailable)")
