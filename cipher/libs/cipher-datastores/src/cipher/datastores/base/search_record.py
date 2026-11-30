"""Search-record reads the API serves (a stored search, its trail, history), independent of the backend.

Recording, saving and pruning searches stay on the Postgres class. See docs/global-search.md §7.
"""

from abc import ABC, abstractmethod

from cipher.schemas.interaction.search_record import PaginatedSearchHistory, SearchRecord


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
