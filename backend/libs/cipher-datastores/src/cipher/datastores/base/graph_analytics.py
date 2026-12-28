"""Precomputed graph rankings and communities.

Independent of the backend that stores them. See docs/datastores.md.
"""

from abc import ABC, abstractmethod
from datetime import datetime

from cipher.schemas.graph.analytics import GraphOverview, GraphOverviewParameters


class GraphAnalyticsRepository(ABC):
    """Precomputed graph rankings and communities."""

    @abstractmethod
    async def changes_since(self, *, dataset_id: str, since: datetime) -> int:
        """Relationships added or changed in the dataset after `since` (what a recompute would pick up)."""

    @abstractmethod
    async def overview(self, params: GraphOverviewParameters, *, summary: dict | None = None) -> GraphOverview:
        """The communities and their links; with `params.community`, also its members, edges and outside neighbours.

        `summary` is what the latest run stored (`community_summary`); without it (a run from before it was
        stored) it is computed, which reads the whole graph.
        """
