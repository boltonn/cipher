"""Global-search name lookups (files, events, places lanes), independent of the backend.

Totals are capped: counting stops past `COUNT_CAP`, so a common word never pays for an exact count.
See docs/global-search.md.
"""

from abc import ABC, abstractmethod
from datetime import datetime

from cipher.schemas.graph.event import Event
from cipher.schemas.graph.location import Location
from cipher.schemas.ingestion.file import File
from cipher.schemas.interaction.global_search import Lane

COUNT_CAP = 100


class GlobalSearchRepository(ABC):
    """Files by filename, events by title, places by name."""

    @abstractmethod
    async def files_by_name(
        self,
        *,
        query: str,
        dataset_ids: list[str] | None,
        filetype_groups: list[str] | None = None,
        limit: int = 5,
        cap: int = COUNT_CAP,
    ) -> Lane[File]:
        """Files whose filename contains `query`, newest first."""

    @abstractmethod
    async def events_by_title(
        self,
        *,
        query: str,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 3,
        cap: int = COUNT_CAP,
    ) -> Lane[Event]:
        """Events whose title contains `query`, most recent first."""

    @abstractmethod
    async def places_by_name(self, *, query: str, limit: int = 3, cap: int = COUNT_CAP) -> Lane[Location]:
        """Locations whose name contains `query`, by name."""
