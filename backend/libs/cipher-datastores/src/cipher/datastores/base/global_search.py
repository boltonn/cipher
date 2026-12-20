"""Global-search name lookups (files and places lanes; the others use their pages' searches), independent of the backend.

Totals are capped: counting stops past `COUNT_CAP`, so a common word never pays for an exact count.
See docs/search.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.graph.location import Location
from cipher.schemas.ingestion.file import File
from cipher.schemas.interaction.global_search import Lane

COUNT_CAP = 100


class GlobalSearchRepository(ABC):
    """Files by filename, places by name."""

    @abstractmethod
    async def files_by_name(
        self,
        *,
        query: str,
        dataset_ids: list[str] | None,
        filetype_groups: list[str] | None = None,
        limit: int = 5,
        offset: int = 0,
        cap: int = COUNT_CAP,
    ) -> Lane[File]:
        """Files whose filename contains `query`, newest first."""

    @abstractmethod
    async def places_by_name(
        self, *, query: str, limit: int = 3, offset: int = 0, cap: int = COUNT_CAP
    ) -> Lane[Location]:
        """Locations whose name contains `query`, by name."""
