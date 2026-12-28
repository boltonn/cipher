from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import Field, computed_field

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas._base.common import PaginatedResponse, SortOrder

HistogramGranularity = Literal["day", "week", "month"]


class DatasetSortField(StrEnum):
    NAME = "name"
    DATE_CREATED = "date_created"
    DATE_LAST_UPDATED = "date_last_updated"
    FILE_COUNT = "file_count"
    TOTAL_SIZE_BYTES = "total_size_bytes"
    FILETYPE_COUNT = "filetype_count"


class DatasetKind(StrEnum):
    """`files`: ingested files under triage. `deck`: curated knowledge (entities, relationships, events), no files."""

    FILES = "files"
    DECK = "deck"


class DatasetBase(BaseModel):
    name: str = Field(max_length=255, description="Name of the dataset")
    description: str | None = Field(None, description="Description of the dataset")
    kind: DatasetKind = Field(
        default=DatasetKind.FILES, description="files (ingested data) or deck (curated knowledge)"
    )
    is_discoverable: bool = Field(
        default=False, description="Listed (locked) for users who aren't members, so they know it exists"
    )
    is_open: bool = Field(
        default=False, description="Readable by every signed-in user without membership (reference decks only)"
    )


class DatasetCreate(DatasetBase):
    id: str = Field(
        default_factory=lambda: str(uuid4()),
        description="Unique identifier for the dataset",
    )

    @computed_field
    @property
    def date_created(self) -> datetime:
        """Automatically set the creation date to now."""
        return datetime.now(UTC)

    @computed_field
    @property
    def date_last_updated(self) -> datetime:
        """Automatically set the last updated date to now."""
        return datetime.now(UTC)


class DeckCreate(BaseModel):
    """A new deck: a dataset of curated knowledge. Its creator becomes its first member."""

    name: str = Field(max_length=255, description="Name of the deck")
    description: str | None = Field(default=None, description="What the deck collects")


class DatasetUpdate(BaseModel):
    name: str | None = Field(None, description="Name of the dataset")
    description: str | None = Field(None, description="Description of the dataset")
    is_discoverable: bool | None = Field(default=None, description="Listed (locked) for non-members")
    is_open: bool | None = Field(default=None, description="Readable by every signed-in user")

    @computed_field
    @property
    def date_last_updated(self) -> datetime:
        """Automatically set the last updated date to now."""
        return datetime.now(UTC)


class Dataset(DatasetBase):
    id: str = Field(description="Unique identifier")
    date_created: datetime = Field(description="When the record was created")
    date_last_updated: datetime = Field(description="When the record was last changed")
    date_staged: datetime | None = Field(
        None,
        description="When staging first completed (files loaded + typed). Null until then.",
    )

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "123e4567-e89b-12d3-a456-426614174000",
                "name": "My Dataset",
                "description": "A sample dataset",
                "date_created": "2024-01-01T12:00:00Z",
                "date_last_updated": "2024-01-02T12:00:00Z",
                "date_staged": "2024-01-01T12:30:00Z",
            }
        },
    }


class DatasetUploadResult(BaseModel):
    """A dataset made from uploaded files: stored under `UPLOADS_URI`, staging queued for a worker."""

    dataset: Dataset
    file_count: int = Field(description="Files stored")
    uri: str = Field(description="Where the files were stored, which staging reads from")
    plan_id: str = Field(description="The run plan that stages them")


class DatasetPublic(Dataset):
    """A dataset as the current user sees it."""

    has_access: bool = Field(
        default=True, description="Whether the current user can open, triage and search it (false: discoverable only)"
    )


class DatasetSummary(DatasetPublic):
    """A dataset enriched with aggregate stats over its files."""

    file_count: int = Field(0, description="Number of files loaded into this dataset")
    total_size_bytes: int = Field(0, description="Total size in bytes of all files in this dataset")
    filetype_count: int = Field(0, description="Number of distinct file types in this dataset")
    member_count: int = Field(0, description="Users with explicit membership (admins see every dataset regardless)")


class DatasetsRequest(BaseModel):
    query: str | None = Field(None, description="Optional search query to filter datasets")
    kind: DatasetKind | None = Field(default=None, description="Only files datasets, or only decks")
    date_created_from: datetime | None = Field(None, description="Filter datasets created after this date")
    date_created_to: datetime | None = Field(None, description="Filter datasets created before this date")
    date_last_updated_from: datetime | None = Field(None, description="Filter datasets last updated after this date")
    date_last_updated_to: datetime | None = Field(None, description="Filter datasets last updated before this date")
    limit: int = Field(10, description="Number of datasets to return", ge=1, le=100)
    page: int = Field(1, description="Page number for pagination", ge=1)
    sort_by: DatasetSortField = Field(default=DatasetSortField.NAME)
    sort_order: SortOrder = Field(SortOrder.DESC, description="Sort order when listing the dataset")


class PaginatedDatasetsResponse(PaginatedResponse):
    data: list[DatasetSummary] = Field(description="List of datasets on the current page")


class FiletypeBreakdownItem(BaseModel):
    """File count for a single filetype or filetype group."""

    filetype: str
    count: int
    filetype_group: str | None = Field(default=None, description="A filetype's group; none on a group's own count")


class LoadHistogramBucket(BaseModel):
    """File count for a single time bucket, e.g. one day/week/month."""

    date_bucket: datetime
    count: int


class DatasetStatsRequest(BaseModel):
    """Date range, bucket granularity, and drill-down filters for a dataset's stats breakdown."""

    date_from: datetime | None = Field(None, description="Only include files loaded on/after this date")
    date_to: datetime | None = Field(None, description="Only include files loaded on/before this date")
    granularity: HistogramGranularity = Field("day", description="Time bucket size for the load histogram")
    filetype: str | None = Field(None, description="Only include files of this filetype")
    filetype_group: str | None = Field(None, description="Only include files in this filetype group")


class DatasetStatsResponse(BaseModel):
    """Aggregate stats for a dataset's files, scoped to the requested date range."""

    total_files: int = Field(description="Total files matching the date range")
    total_size_bytes: int = Field(description="Total size in bytes of files matching the date range")
    by_filetype: list[FiletypeBreakdownItem] = Field(description="File count broken down by filetype")
    by_filetype_group: list[FiletypeBreakdownItem] = Field(description="File count broken down by filetype group")
    loaded_over_time: list[LoadHistogramBucket] = Field(
        description="File count per time bucket, ordered chronologically"
    )


class FiletypeGroupInventory(BaseModel):
    """File count + size for one filetype group in a dataset."""

    filetype_group: str
    count: int
    size_bytes: int


class DatasetStagingSummary(BaseModel):
    """Whether a dataset has finished staging, plus the inventory that fixes.

    Staging is the milestone that unlocks enrichment planning: every file loaded
    and typed, so counts and sizes per `filetype_group` are known and rough
    per-enrichment time estimates can be produced.
    """

    dataset_id: str = Field(description="Dataset this belongs to")
    is_staged: bool
    date_staged: datetime | None = None
    file_count: int = 0
    total_size_bytes: int = 0
    by_group: list[FiletypeGroupInventory] = Field(default_factory=list)


class DiscoverableMatch(BaseModel):
    """A discoverable dataset the reader isn't a member of that also matches their search."""

    dataset_id: str
    dataset_name: str


class DiscoverableMatches(BaseModel):
    """Which discoverable datasets outside the reader's access also match a search: names only, never content."""

    datasets: list[DiscoverableMatch] = Field(default_factory=list)
