"""Which analytics ran on which files, and what failed.

Independent of the backend that stores them. See docs/datastores.md.
"""

from abc import ABC, abstractmethod
from collections.abc import Mapping

from cipher.schemas.ingestion.enrichment import EnrichableType, EnrichmentType, FiletypeSelection, ProcessingStatus


class EnrichmentRepository(ABC):
    """Which analytics ran on which files, and what failed."""

    @abstractmethod
    async def get_enrichment_stats(
        self,
        enrichable_type: EnrichableType | None = None,
        dataset_id: str | None = None,
        enrichment_type: EnrichmentType | None = None,
        files: Mapping[EnrichmentType, FiletypeSelection] | None = None,
    ) -> dict[EnrichmentType, dict[ProcessingStatus, int]]:
        """Get statistics grouped by enrichment type and status; with `files`, of the files each type is set to read."""

    @abstractmethod
    async def get_failure_reason_summary(
        self, dataset_id: str, enrichment_type: EnrichmentType
    ) -> list[tuple[str | None, int]]:
        """Distinct failure messages for a dataset + analytic, most common first."""

    @abstractmethod
    async def get_failed_enrichments(
        self,
        dataset_id: str,
        enrichment_type: EnrichmentType,
        limit: int = 200,
        offset: int = 0,
    ) -> tuple[int, list[dict]]:
        """Failed enrichment rows for a dataset + analytic, newest first, with file identity."""

    @abstractmethod
    async def retry_failed_enrichments(
        self,
        enrichment_ids: list[str] | None = None,
        enrichment_type: EnrichmentType | None = None,
        enrichable_type: EnrichableType | None = None,
        dataset_id: str | None = None,
    ) -> int:
        """Reset failed enrichments back to pending with a fresh retry budget."""

    @abstractmethod
    async def delete_unfinished_for_files(self, file_ids: list[str]) -> int:
        """Drop these files' not-yet-completed enrichment rows, e.g. ones queued under a wrong filetype."""

    @abstractmethod
    async def delete_by_dataset_files(self, dataset_id: str) -> int:
        """Delete FILE-type enrichments for every file in a dataset.

        `enrichable_id` is polymorphic (no real FK), so these rows don't
        cascade-delete when a dataset's files do -- called before deleting a
        dataset to avoid leaving orphaned enrichment rows behind.
        """
