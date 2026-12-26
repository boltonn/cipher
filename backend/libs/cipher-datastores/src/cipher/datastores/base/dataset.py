"""Dataset reads and writes the API uses (the datasets list, a dataset's stats and staging), independent of the backend.

See docs/datastores.md.
"""

from abc import ABC, abstractmethod
from collections.abc import Collection

from cipher.schemas.ingestion.dataset import (
    Dataset,
    DatasetCreate,
    DatasetsRequest,
    DatasetStagingSummary,
    DatasetStatsRequest,
    DatasetStatsResponse,
    DatasetUpdate,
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

    @abstractmethod
    async def delete_dataset(self, dataset_id: str) -> bool:
        """Delete a dataset by ID (and from every user's selection). Returns True if deleted, False if not found.

        Images (and their faces) are keyed by content, not dataset: the ones no other dataset's file still has
        are deleted with it. So are the tags on its content, entities and events that no longer exist anywhere
        (content another dataset still holds keeps its tags).
        """

    @abstractmethod
    async def add_dataset(self, dataset: DatasetCreate) -> Dataset:
        """Add a new dataset if it doesn't exist, otherwise return the existing dataset."""

    @abstractmethod
    async def update_dataset(self, dataset_id: str, data: DatasetUpdate) -> Dataset:
        """Update a dataset by ID."""

    @abstractmethod
    async def get_by_name(self, name: str) -> Dataset | None:
        """Get a dataset by name."""
