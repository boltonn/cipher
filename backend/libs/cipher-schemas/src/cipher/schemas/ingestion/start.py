"""The guided start: check the computer, pick a folder on a plugged-in drive, choose analytics, go."""

from datetime import datetime

from pydantic import Field

from cipher.schemas._base.base import BaseModel, EnumStr
from cipher.schemas.ingestion.dataset import FiletypeBreakdownItem
from cipher.schemas.ingestion.enrichment import EnrichmentType
from cipher.schemas.ingestion.run_plan import STAGING_RUN, RunStatus

COMPUTER_CHECK_NOTE = "System check"
"""The note on a system check's plan: how its runs are told from a dataset's."""

STAGING_STEPS = (STAGING_RUN, EnrichmentType.ARCHIVE_EXTRACTION.value)
"""What staging a folder runs: listing and typing its files, then the ones inside archives."""


class CheckedStep(BaseModel):
    """One step of a computer check."""

    step_type: EnumStr
    status: RunStatus
    unit: EnumStr = Field(default="file", description="What `unit_count` counts: files, images, pages")
    unit_count: int = Field(default=0, description="How many it went through")
    duration_seconds: float | None = Field(default=None, description="Time that took, loading its models left out")
    error_message: str | None = Field(default=None, description="Why it failed")


class ComputerCheck(BaseModel):
    """The latest check of this computer, or what the first one will run."""

    date_created: datetime | None = Field(default=None, description="None while there hasn't been one")
    steps: list[CheckedStep] = Field(default_factory=list)


class StartStatus(BaseModel):
    """Whether the guided start is offered here, and whether this computer is ready for it."""

    is_available: bool = Field(description="Data drives can be browsed from the app (`DRIVES_DIR` is set)")
    computer: str = Field(description="GPUs, processor and memory")
    has_gpu: bool = Field(description="An NVIDIA GPU with a working driver was found")
    is_on_battery: bool = Field(description="Not plugged in: far slower, so the check waits for the charger")
    is_timed: bool = Field(description="A computer check finished on this hardware, so estimates are its own")
    has_results: bool = Field(description="An analytic has finished on real files; until then the menu is hidden")
    is_checking: bool = Field(description="A computer check is running")
    check: ComputerCheck


class StartRequest(BaseModel):
    """Begin a dataset from a folder on a data drive."""

    name: str = Field(min_length=1, max_length=255, description="Name of the new dataset")
    path: str = Field(description="Folder to read; its files stay where they are")


class DriveFolder(BaseModel):
    """A folder that can be opened or chosen."""

    name: str
    path: str
    date_modified: datetime | None = Field(default=None)
    total_bytes: int | None = Field(default=None, description="Size of the drive, when the folder is one")
    free_bytes: int | None = Field(default=None, description="Space left on the drive, when the folder is one")


class DriveFile(BaseModel):
    """A file as its folder lists it; its type is taken from its name, nothing is read."""

    name: str
    filetype: str
    filetype_group: str
    size_bytes: int
    date_modified: datetime | None = Field(default=None)


class DriveListing(BaseModel):
    """What sits directly in one folder."""

    path: str
    name: str
    parent: str | None = Field(default=None, description="The folder above; none at the list of drives")
    folders: list[DriveFolder] = Field(default_factory=list)
    files: list[DriveFile] = Field(default_factory=list, description="By name; the first ones when there are many")
    file_count: int = Field(default=0, description="Files directly in this folder, not below it")


class DriveSummary(BaseModel):
    """Everything in a folder and below it, counted without reading any of it."""

    file_count: int
    size_bytes: int
    by_filetype_group: list[FiletypeBreakdownItem] = Field(default_factory=list, description="Largest first")
    read_last_count: int = Field(
        default=0,
        description="Large files no analytic reads, by name: read after the analytics, unless there are no others",
    )
    read_last_bytes: int = Field(default=0, description="The size of those")
    is_complete: bool = Field(description="False when there was more than could be counted quickly")
    dataset_id: str | None = Field(default=None, description="The dataset this folder was last processed into")
