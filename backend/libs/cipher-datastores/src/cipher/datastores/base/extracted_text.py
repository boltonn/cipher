"""Extracted-text reads the API serves, independent of the backend that stores them.

Writes and processing (upserts, batch lookups for extraction steps) stay on the Postgres class.
See docs/datastores.md.
"""

from abc import ABC, abstractmethod
from datetime import datetime

from cipher.schemas.content.email import ConversationEmailText
from cipher.schemas.content.extraction import ExtractedText
from cipher.schemas.ingestion.file import FileCopy


class ExtractedTextRepository(ABC):
    """A file's extracted text, and the emails related to it."""

    @abstractmethod
    async def get_by_file_id(self, file_id: str) -> ExtractedText | None:
        """The extracted text of a file, if it has been extracted."""

    @abstractmethod
    async def get_copy_cards(
        self, *, text_ids: list[str], dataset_ids: frozenset[str] | None
    ) -> dict[str, list[FileCopy]]:
        """Per text, the files holding it in `dataset_ids` (None: all), earliest first, at most `MAX_COPIES` each."""

    @abstractmethod
    async def get_email_copies(
        self, meaningful_hash: str, exclude_file_id: str, dataset_ids: frozenset[str] | None
    ) -> list[str]:
        """Other email files with this meaningful hash (the same message), in `dataset_ids` (None: all)."""

    @abstractmethod
    async def get_conversation_emails(
        self, conversation_id: str, file_id: str, dataset_ids: frozenset[str] | None
    ) -> list[ConversationEmailText]:
        """The emails sharing `conversation_id` in `dataset_ids` (None: all), each with its text, copies listed once."""

    @abstractmethod
    async def get_subject_candidates(
        self, subject_key: str, file_id: str, date_from: datetime, date_to: datetime, dataset_id: str
    ) -> list[ConversationEmailText]:
        """Emails in `dataset_id` sent between the dates whose subject contains `subject_key`, each with its text."""
