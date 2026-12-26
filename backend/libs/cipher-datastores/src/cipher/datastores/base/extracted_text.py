"""Extracted-text reads and writes the API uses, independent of the backend that stores them.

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

    @abstractmethod
    async def get_by_id(self, text_id: str) -> ExtractedText | None:
        """A text seen through its earliest copy the session can see."""

    @abstractmethod
    async def set_mentions_checked(self, *, text_id: str, is_checked: bool, reviewed_by: str) -> None:
        """Mark (or unmark) every mention in a text as right -- a checked text is gold / retraining data.

        Checking also counts as correcting (pipeline re-runs keep its mentions); unchecking leaves that alone.

        Args:
            text_id: The text, shared by every copy of it.
            is_checked: True once its mentions are right, whether or not any needed fixing.
            reviewed_by: The user marking it.
        """

    @abstractmethod
    async def get_text_ids(self, file_ids: list[str]) -> dict[str, str]:
        """`file_id -> text_id` for the subset of `file_ids` that have a text."""

    @abstractmethod
    async def get_copies(self, text_id: str, dataset_ids: frozenset[str] | None = None) -> list[str]:
        """The files holding this text, oldest first, limited to `dataset_ids` (None: all)."""
