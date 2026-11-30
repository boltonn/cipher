"""Dataset reads the API serves (the datasets list, a dataset's stats and staging), independent of the backend.

Creating, updating and deleting datasets stay on the Postgres class. See docs/elasticsearch-read-model.md.
"""

from abc import ABC, abstractmethod
from collections.abc import Collection

from cipher.schemas.ingestion.dataset import (
    Dataset,
    DatasetsRequest,
    DatasetStagingSummary,
    DatasetStatsRequest,
    DatasetStatsResponse,
    PaginatedDatasetsResponse,
)


class DatasetRepository(ABC):
    """Datasets with their file statistics."""

    @abstractmethod
    async def get_dataset_by_id(self, dataset_id: str) -> Dataset | None:
        """A dataset by id."""

    @abstractmethod
    async def get_datasets(
        self, request: DatasetsRequest | dict | None = None, *, accessible_ids: Collection[str] | None = None
    ) -> PaginatedDatasetsResponse:
        """The caller's datasets (`accessible_ids`, None: all) plus discoverable ones, with file and member counts."""

    @abstractmethod
    async def get_dataset_stats(self, dataset_id: str, request: DatasetStatsRequest) -> DatasetStatsResponse:
        """A dataset's files by filetype, filetype group and load time, over a date range."""

    @abstractmethod
    async def get_staging_summary(self, dataset_id: str) -> DatasetStagingSummary:
        """Files and sizes per filetype group, and whether staging has completed."""
