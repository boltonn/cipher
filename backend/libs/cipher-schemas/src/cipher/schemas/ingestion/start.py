"""The guided start: check the computer, pick a folder on a plugged-in drive, choose analytics, go."""

from datetime import datetime

from pydantic import Field

from cipher.schemas._base.base import BaseModel, EnumStr
from cipher.schemas.ingestion.enrichment import EnrichmentType
from cipher.schemas.ingestion.run_plan import RunStatus

COMPUTER_CHECK_NOTE = "System check"
"""The note on a system check's plan: how its runs are told from a dataset's."""

FINDING_STEPS = (EnrichmentType.ARCHIVE_EXTRACTION, EnrichmentType.TEXT_EXTRACTION)
"""What runs over a folder before its analytics are chosen, so their times are counted rather than guessed."""


class CheckedStep(BaseModel):
    """One step of a computer check."""

    step_type: EnumStr
    status: RunStatus
    error_message: str | None = Field(default=None, description="Why it failed")


class ComputerCheck(BaseModel):
    """The latest check of this computer."""

    date_created: datetime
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
    check: ComputerCheck | None = Field(default=None, description="None until the running check has queued its steps")


class StartRequest(BaseModel):
    """Begin a dataset from a folder on a data drive."""

    name: str = Field(min_length=1, max_length=255, description="Name of the new dataset")
    path: str = Field(description="Folder to read; its files stay where they are")


class DriveFolder(BaseModel):
    """A folder that can be opened or chosen."""

    name: str
    path: str


class DriveListing(BaseModel):
    """One folder's content: the folders in it, and how many files sit directly in it."""

    path: str
    name: str
    parent: str | None = Field(default=None, description="The folder above; none at the list of drives")
    folders: list[DriveFolder] = Field(default_factory=list)
    file_count: int = Field(default=0, description="Files directly in this folder, not below it")
