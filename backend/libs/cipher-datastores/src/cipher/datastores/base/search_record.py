"""Search-record reads and writes the API uses (a stored search, its trail, history), independent of the backend.

See docs/search.md §8.
"""

from abc import ABC, abstractmethod

from cipher.schemas.interaction.search_record import PaginatedSearchHistory, SearchRecord, SearchRequest


class SearchRecordRepository(ABC):
    """Users' stored searches: questions, never results."""

    @abstractmethod
    async def get(self, search_id: str) -> SearchRecord | None:
        """One record by id, regardless of owner (the caller enforces privacy)."""

    @abstractmethod
    async def trail(self, search_id: str, *, max_steps: int = 20) -> list[SearchRecord]:
        """`search_id` and the searches it was narrowed from, oldest first (same owner only)."""

    @abstractmethod
    async def get_ai(self, search_id: str) -> dict | None:
        """The cached AI reading of this search, if any."""

    @abstractmethod
    async def history(
        self, *, user_id: str, saved: bool | None = None, page: int = 1, limit: int = 20
    ) -> PaginatedSearchHistory:
        """`user_id`'s searches, most recently run first; `saved` keeps only saved or unsaved ones."""

    @abstractmethod
    async def record(self, *, user_id: str, request: SearchRequest) -> SearchRecord:
        """Store `request` for `user_id`, or bump the existing record of the same question."""

    @abstractmethod
    async def save_ai(self, search_id: str, reading: dict) -> None:
        """Cache the AI reading so Back/reload never asks the model again."""

    @abstractmethod
    async def set_saved(self, search_id: str, *, saved: bool, name: str | None = None) -> SearchRecord:
        """Save (kept past pruning, optionally named) or unsave a search."""
