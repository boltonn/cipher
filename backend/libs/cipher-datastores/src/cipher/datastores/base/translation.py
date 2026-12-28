"""Translations and their review.

Independent of the backend that stores them. See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.content.translation import Translation, TranslationReviewItem


class TranslationRepository(ABC):
    """Translations and their review."""

    @abstractmethod
    async def dataset_ids(self, translation_id: str) -> list[str] | None:
        """The datasets a translation was made for; None when it doesn't exist."""

    @abstractmethod
    async def list_for_review(
        self, *, dataset_ids: list[str] | None, limit: int, offset: int
    ) -> tuple[list[TranslationReviewItem], int]:
        """Uncorrected translations with issues, in these datasets (None: all).

        The passages most chunks hold come first (one correction fixes each of them), then most issues.
        """

    @abstractmethod
    async def correct(self, translation_id: str, *, text_translated: str, corrected_by: str) -> Translation | None:
        """An analyst's fix: keep the model's output in `text_machine`, clear the issues."""
