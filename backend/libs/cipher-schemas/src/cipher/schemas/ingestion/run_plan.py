"""Run plans: the steps an admin queues for a dataset, run by `cipher worker` (docs/pipeline.md).

Users ask for datasets and analytics through GitHub issues (`dataset_request`); running is an
admin's job.

A plan is a set of `enrichment_run` rows sharing a `plan_id`. Each row is one step: a
`cipher` command with its parameters, the pool of host it needs (`cpu` / `gpu`), the
services it calls (the LLM), and the steps of the same plan it waits for.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any, NamedTuple, Protocol

from pydantic import Field, SerializationInfo, field_serializer, model_validator

from cipher.schemas._base.base import BaseModel, EnumStr, StrEnum, camelize_keys
from cipher.schemas.graph.analytics import GRAPH_ANALYTICS_RUN
from cipher.schemas.ingestion.dataset import FiletypeBreakdownItem
from cipher.schemas.ingestion.dataset_request import (
    ANALYTIC_COMMANDS,
    ANALYTIC_PARAM_MODELS,
    AnalyticRequest,
    EmblemDetectionParams,
    EntityExtractionParams,
    EventExtractionParams,
    FiletypeParams,
    OcrParams,
    TableExtractionParams,
    TextStepParams,
    _AnalyticParams,
)
from cipher.schemas.ingestion.enrichment import (
    DEFAULT_FILETYPE_GROUPS,
    ENRICHMENT_DEPENDENCIES,
    ENRICHMENT_RUNS_AFTER,
    FILE_PRODUCERS,
    READABLE_FILES,
    RESOLUTION_RUN,
    EnrichmentType,
    FiletypeSelection,
)
from cipher.schemas.ingestion.estimation import ESTIMATE_ORDER, EstimateAssumptions, files_to_read

STAGING_RUN = "staging"
FACE_COOCCURRENCE_RUN = "face_cooccurrence"
DATASET_PROFILE_RUN = "dataset_profile"
REMAINING_FILES_RUN = "remaining_files"
"""Stages the large files staging left for last (`StagingParams.leave_large`)."""

FOLLOW_UP_STEPS: tuple[str, ...] = (
    RESOLUTION_RUN,
    FACE_COOCCURRENCE_RUN,
    DATASET_PROFILE_RUN,
    GRAPH_ANALYTICS_RUN,
    REMAINING_FILES_RUN,
)
"""Proposed after a plan finishes. Graph analytics is also queued on its own from the graph page.

The remaining files come last: reading a large one slows whatever else reads the drive (on a USB hard disk photos went
from 108 to 17 a second)."""

STEP_COMMANDS: dict[str, str] = {
    STAGING_RUN: "load-files",
    **{enrichment_type.value: command for enrichment_type, command in ANALYTIC_COMMANDS.items()},
    RESOLUTION_RUN: "resolve-entities",
    FACE_COOCCURRENCE_RUN: "link-face-cooccurrence",
    DATASET_PROFILE_RUN: "profile-dataset",
    GRAPH_ANALYTICS_RUN: "graph-analytics",
    REMAINING_FILES_RUN: "load-remaining-files",
}
"""The `cipher` command behind every plannable step."""

STEP_ORDER: tuple[str, ...] = (
    STAGING_RUN,
    *(enrichment_type.value for enrichment_type in ESTIMATE_ORDER),
    *FOLLOW_UP_STEPS,
)


class StagingParams(_AnalyticParams):
    """`cipher load-files`: crawl a directory or `s3://bucket/prefix/` into `file` rows."""

    uri: str = Field(default="", description="Directory or s3://bucket/prefix/ to stage from (read-only)")
    include: list[str] = Field(default_factory=list, description="Globs a file's path must match (any)")
    exclude: list[str] = Field(default_factory=list, description="Globs that drop a file (any)")
    limit: int | None = Field(default=None, ge=1, description="Stop after this many files")
    leave_large: bool = Field(
        default=False,
        description="Leave large files that no analytic reads, such as videos, for `cipher load-remaining-files`",
    )


class LargeFiles(BaseModel):
    """In staging's progress: the large files that no analytic reads, such as videos."""

    count: int
    bytes: int
    by_filetype: list[FiletypeBreakdownItem] = Field(description="Most first")
    is_left: bool = Field(description="Left for `remaining_files`; false when the folder holds nothing else")


class StepPool(StrEnum):
    """The kind of host a step must run on."""

    CPU = "cpu"
    GPU = "gpu"


class RunService(StrEnum):
    """A shared server a step calls over HTTP; workers cap how many steps use one at once."""

    LLM = "llm"


class RunStatus(StrEnum):
    """`enrichment_run.status`. `queued` rows are plan steps not yet started."""

    QUEUED = "queued"
    RUNNING = "running"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    FAILED = "failed"
    STOPPED = "stopped"


HEARTBEAT_SECONDS = 30
"""How often a running step (and every `record_run`) stamps `date_heartbeat`."""
HEARTBEAT_TIMEOUT_SECONDS = 120
"""A `running` row whose heartbeat is older than this has lost its process."""

NOT_STARTED: frozenset[RunStatus] = frozenset({RunStatus.QUEUED})
LIVE: frozenset[RunStatus] = frozenset({RunStatus.RUNNING, RunStatus.CANCELLING})
FINISHED: frozenset[RunStatus] = frozenset(
    {RunStatus.CANCELLED, RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.STOPPED}
)

# Steps that read or rewrite the whole dataset (or claim files their own way): one at a time
# per dataset, never split across hosts.
DATASET_WIDE_STEPS: frozenset[str] = frozenset(
    {
        STAGING_RUN,
        EnrichmentType.ARCHIVE_EXTRACTION.value,
        EnrichmentType.FACE_MATCHING.value,
        EnrichmentType.FACE_CLUSTERING.value,
        EnrichmentType.EMBLEM_DETECTION.value,
        EnrichmentType.EMBLEM_MATCHING.value,
        EnrichmentType.CONTACT_EXTRACTION.value,
        EnrichmentType.RELATIONSHIP_EXTRACTION.value,
        EnrichmentType.TABLE_EXTRACTION.value,
        *FOLLOW_UP_STEPS,
    }
)

_GPU_STEPS: frozenset[str] = frozenset(
    {
        EnrichmentType.TEXT_EMBEDDING.value,
        EnrichmentType.IMAGE_EMBEDDING.value,
        EnrichmentType.FACE_DETECTION.value,
        EnrichmentType.PLATE_DETECTION.value,
    }
)


class StepRequirements(BaseModel):
    """Where a step can run and what it shares."""

    pool: StepPool
    services: list[RunService] = Field(default_factory=list)
    is_dataset_wide: bool = Field(default=False, description="One at a time per dataset; never split across hosts")


def step_params(step_type: str, parameters: dict[str, Any]) -> _AnalyticParams | None:
    """Validated parameter model for a step, or `None` for a step that takes none."""
    if step_type == STAGING_RUN:
        return StagingParams.model_validate(parameters)
    if step_type in FOLLOW_UP_STEPS:
        if parameters:
            raise ValueError(f"{step_type} does not accept parameters")
        return None
    request = AnalyticRequest(enrichment_type=EnrichmentType(step_type), parameters=parameters)
    model = ANALYTIC_PARAM_MODELS.get(request.enrichment_type)
    return model.model_validate(request.parameters) if model else None


def step_requirements(step_type: str, parameters: dict[str, Any]) -> StepRequirements:
    """The pool, services and scope of a step, from its type and parameters.

    Args:
        step_type: An `EnrichmentType` value, `staging`, or a follow-up step.
        parameters: The step's parameters (either casing).
    """
    params = step_params(step_type, parameters)
    is_gpu = step_type in _GPU_STEPS
    uses_llm = step_type in {
        EnrichmentType.SIGNATURE_EXTRACTION.value,
        EnrichmentType.TEXT_SUMMARIZATION.value,
        EnrichmentType.TRANSLATION.value,
        EnrichmentType.IDENTITY_DOCUMENT.value,
    }
    match step_type:
        case EnrichmentType.ENTITY_EXTRACTION.value if isinstance(params, EntityExtractionParams):
            uses_llm = params.extractor == "llm"
            is_gpu = not uses_llm
        case EnrichmentType.EMBLEM_DETECTION.value if isinstance(params, EmblemDetectionParams):
            uses_llm = params.read
        case EnrichmentType.EVENT_EXTRACTION.value if isinstance(params, EventExtractionParams):
            uses_llm = params.llm
            is_gpu = params.llm and params.gate
        case EnrichmentType.TABLE_EXTRACTION.value if isinstance(params, TableExtractionParams):
            detectors = {name.strip() for name in params.detectors.split(",")}
            uses_llm = "llm" in detectors
            is_gpu = bool(detectors & {"gliner", "nerd"})
    return StepRequirements(
        pool=StepPool.GPU if is_gpu else StepPool.CPU,
        services=[RunService.LLM] if uses_llm else [],
        is_dataset_wide=step_type in DATASET_WIDE_STEPS,
    )


# List params whose repeatable CLI option is singular (`filetype_groups` → `--filetype-group G --filetype-group H`).
LIST_OPTIONS: dict[str, str] = {
    "filetype_groups": "filetype_group",
    "filetypes": "filetype",
    "exclude_filetypes": "exclude_filetype",
}


def step_command(step_type: str, parameters: dict[str, Any], *, dataset_id: str) -> list[str]:
    """The `cipher` argv for a step, with only the options that differ from their defaults."""
    args = [STEP_COMMANDS[step_type]]
    params = step_params(step_type, parameters)
    if isinstance(params, StagingParams):
        args.append(params.uri)
    args += ["--dataset-id", dataset_id]
    if params is None:
        return args
    defaults = type(params)().model_dump()
    for name, value in params.model_dump(exclude_none=True).items():
        if name == "uri" or value == defaults.get(name):
            continue
        option = LIST_OPTIONS.get(name, name)
        flag = "--" + option.replace("_", "-")
        if name == "filetype_groups" and not value:  # only single filetypes
            flag, value = "--exclude-filetype-group", defaults[name]
        if isinstance(value, bool):
            args.append(flag if value else flag.replace("--", "--no-", 1))
        elif isinstance(value, list):
            args += [token for item in value for token in (flag, str(item))]
        else:
            args += [flag, str(value)]
    return args


def _gains_ocr_text(step: EnrichmentType, parameters: dict[str, Any]) -> bool:
    """Whether a step reads PDFs or images, the only files OCR adds text to, as it is set."""
    if step is EnrichmentType.IDENTITY_DOCUMENT:
        return True
    options = step_params(step, parameters)
    if isinstance(options, TextStepParams):
        files = options.selection()
        # A single filetype may be an image: which group it belongs to isn't known here.
        return files.reads("pdf", group="document") or "image" in files.filetype_groups or bool(files.filetypes)
    return isinstance(options, EventExtractionParams) and options.llm and options.docs


def step_dependencies(step_type: str, planned: set[str], parameters: dict[str, Any] | None = None) -> list[str]:
    """Steps of the same plan this one waits for: planned prerequisites and run-after steps, staging first of all.

    Args:
        step_type: The step.
        planned: Every step type of the plan.
        parameters: The step's options (its defaults when omitted). Its filetype groups decide whether it waits for OCR.
    """
    if step_type == STAGING_RUN:
        return []
    waits = {STAGING_RUN} & planned
    if step_type in FOLLOW_UP_STEPS:
        others = planned - {step_type}
        return sorted(others if step_type == REMAINING_FILES_RUN else (others - set(FOLLOW_UP_STEPS)) | waits)
    step = EnrichmentType(step_type)
    runs_after = ENRICHMENT_RUNS_AFTER.get(step, ())
    if EnrichmentType.OCR in runs_after and not _gains_ocr_text(step, parameters or {}):
        runs_after = tuple(other for other in runs_after if other is not EnrichmentType.OCR)
    before = ENRICHMENT_DEPENDENCIES.get(step, ()) + runs_after
    waits |= {dep.value for dep in before} & planned
    if EnrichmentType.ARCHIVE_EXTRACTION.value in planned and step_type != EnrichmentType.ARCHIVE_EXTRACTION.value:
        waits.add(EnrichmentType.ARCHIVE_EXTRACTION.value)
    return sorted(waits)


def required_steps(step_type: str) -> frozenset[str]:
    """The steps this one can't do anything without. The others it waits for only have to end, however they end."""
    if step_type == STAGING_RUN:
        return frozenset()
    if step_type in FOLLOW_UP_STEPS:
        return frozenset({STAGING_RUN})
    needs = ENRICHMENT_DEPENDENCIES.get(EnrichmentType(step_type), ())
    # Without what is inside archives there are still the files outside them.
    return frozenset({STAGING_RUN, *(need.value for need in needs if need is not EnrichmentType.ARCHIVE_EXTRACTION)})


class PlannedRow(Protocol):
    """What `plan_outlook` reads of an `enrichment_run` row."""

    enrichment_type: Any
    status: Any
    depends_on: Any


class PlanOutlook(NamedTuple):
    """Which queued steps of a plan can start now, and which never will."""

    ready: frozenset[str]
    blocked: frozenset[str]


def plan_outlook(rows: Iterable[PlannedRow]) -> PlanOutlook:
    """Sort out a plan's queued steps. `rows` are all of its rows; a step several hosts shared has more than one."""
    statuses: dict[str, set[str]] = defaultdict(set)
    waits_for: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        statuses[row.enrichment_type].add(row.status)
        waits_for[row.enrichment_type].update(row.depends_on or [])
    live = {status.value for status in LIVE}
    queued = {step for step, found in statuses.items() if RunStatus.QUEUED.value in found and not found & live}
    running = {step for step, found in statuses.items() if found & live}
    completed = {
        step for step, found in statuses.items() if RunStatus.COMPLETED.value in found and step not in queued | running
    }

    blocked: set[str] = set()
    while newly := {
        step
        for step in queued - blocked
        if any(
            need in blocked or need not in queued | running | completed
            for need in waits_for[step] & required_steps(step)
        )
    }:
        blocked |= newly
    unfinished = (queued | running) - blocked
    return PlanOutlook(
        ready=frozenset(step for step in queued - blocked if not waits_for[step] & unfinished),
        blocked=frozenset(blocked),
    )


def _reads_output_of(step: EnrichmentType, parameters: dict[str, Any]) -> tuple[EnrichmentType, ...]:
    """The analytics whose output a step reads file by file: files they leave out hold nothing for it."""
    if step in FILE_PRODUCERS:
        return ()
    options = step_params(step, parameters)
    if isinstance(options, OcrParams) and not options.all_images:
        return (EnrichmentType.TEXT_EXTRACTION, EnrichmentType.IMAGE_EMBEDDING)  # its images are picked by embedding
    return ENRICHMENT_DEPENDENCIES.get(step, ())


class StepFiles(BaseModel):
    """The files a step reads once the plan's filter and the steps it builds on are taken into account."""

    selection: FiletypeSelection | None = Field(description="None when nothing is left for it to read")
    left_out_by: list[EnrichmentType] = Field(
        default_factory=list, description="Steps it builds on that don't read some of the files it is set to"
    )


def step_files(
    params_by_type: Mapping[EnrichmentType, dict[str, Any]],
    *,
    group_of: Mapping[str, str],
    plan_selection: FiletypeSelection | None = None,
    read_before: Mapping[EnrichmentType, FiletypeSelection] | None = None,
    others: Iterable[EnrichmentType] = (),
) -> dict[EnrichmentType, StepFiles]:
    """The files each step reads: the ones it is set to, less those the plan and the steps it builds on leave out.

    Args:
        params_by_type: The options of each planned step.
        group_of: Each known filetype's group.
        plan_selection: The files the whole plan is limited to.
        read_before: The files earlier runs on the dataset were set to read, per step.
        others: Steps to work out as well, with their default options.
    """
    read_before = read_before or {}
    found: dict[EnrichmentType, StepFiles] = {}
    for step in sorted({*params_by_type, *others}, key=plan_order):
        params = params_by_type.get(step, {})
        selection: FiletypeSelection | None = files_to_read(step, params)
        left_out_by = []
        if plan_selection and step is not EnrichmentType.ARCHIVE_EXTRACTION:
            selection = selection.narrowed_by(plan_selection, group_of=group_of)
        for source in _reads_output_of(step, params):
            earlier = read_before.get(source)
            is_running = source in found and (source in params_by_type or earlier is None)
            if selection is None or not (is_running or earlier):
                continue
            before = found[source].selection if is_running else None
            if before and earlier:
                before = before.joined_with(earlier, group_of=group_of)
            offered = DEFAULT_FILETYPE_GROUPS.get(source) or READABLE_FILES[source].filetype_groups
            left = selection.narrowed_by(before or earlier, group_of=group_of, offered=offered)
            if left != selection:
                left_out_by.append(source)
            selection = left
        found[step] = StepFiles(selection=selection, left_out_by=left_out_by)
    return found


class PlanStep(BaseModel):
    """One step as the wizard sends it."""

    step_type: EnumStr = Field(description="An analytic (`text_extraction`, ...), `staging`, or a follow-up step")
    parameters: dict[str, Any] = Field(
        default_factory=dict, description="The step's options, as on the request form and the cipher command"
    )

    @model_validator(mode="after")
    def _validate(self) -> "PlanStep":
        if self.step_type not in STEP_COMMANDS:
            raise ValueError(f"Unknown step: {self.step_type}")
        params = step_params(self.step_type, self.parameters)
        self.parameters = params.model_dump(by_alias=True, exclude_none=True) if params else {}
        return self


def with_files(step_type: str, parameters: dict[str, Any], selection: FiletypeSelection) -> dict[str, Any]:
    """A step's options set to read just these files; unchanged for a step without file options."""
    options = step_params(step_type, parameters)
    if isinstance(options, TextStepParams):
        return parameters | selection.model_dump(by_alias=True)
    if not isinstance(options, FiletypeParams):
        return parameters
    readable = READABLE_FILES[EnrichmentType(step_type)]
    only = selection.filetypes
    skipped = [*selection.exclude_filetypes, *(t for t in readable.filetypes if t not in only)]
    is_shorter_to_skip = len(skipped) <= len(only) or bool(readable.filetype_groups)
    if selection.filetype_groups == readable.filetype_groups and is_shorter_to_skip:
        return parameters | {"filetypes": [], "excludeFiletypes": skipped}
    return parameters | {"filetypes": only, "excludeFiletypes": []}


class EstimateRequest(BaseModel):
    """What to estimate a dataset's analytics with, where it differs from their defaults."""

    steps: list[PlanStep] = Field(
        default_factory=list, description="The analytics with options of their own, or planned to run again"
    )
    filetype_selection: FiletypeSelection | None = Field(
        default=None, description="Limit every analytic to these files"
    )
    left_out: list[EnrichmentType] = Field(
        default_factory=list,
        description="Analytics that aren't going to run: what they would add for the others isn't counted",
    )
    assumptions: EstimateAssumptions | None = Field(
        default=None, description="What the files are taken to hold where that isn't counted yet"
    )


class RunPlanCreate(BaseModel):
    """Steps an admin queues on a dataset."""

    dataset_id: str = Field(min_length=1)
    note: str | None = Field(default=None, max_length=5000)
    filetype_selection: FiletypeSelection | None = Field(
        default=None,
        description="Limit every step to these files, on top of its own options; kept to offer for the next plan",
    )
    steps: list[PlanStep] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate(self) -> "RunPlanCreate":
        types = [step.step_type for step in self.steps]
        if len(types) != len(set(types)):
            raise ValueError("The same step was planned more than once")
        return self


class CodeVersion(BaseModel):
    """The checkout a plan was approved under, or a step ran on."""

    branch: str | None = Field(default=None, description="Git branch")
    sha: str | None = Field(default=None, description="Git commit")
    lock_hash: str | None = Field(default=None, description="sha256 of uv.lock")


class FindingKind(StrEnum):
    """What a `StepFinding` counts."""

    FILES_WITH_TEXT = "files_with_text"
    SCANNED_FILES = "scanned_files"
    ATTACHMENTS = "attachments"
    IMAGES = "images"
    DOCUMENTS_WITH_IMAGES = "documents_with_images"
    IMAGES_WITH_TEXT = "images_with_text"
    IMAGES_LIKE_IDS = "images_like_ids"
    IMAGES_LIKE_EMBLEMS = "images_like_emblems"
    PASSAGES = "passages"
    LANGUAGES = "languages"
    FILES_NOT_IN_ENGLISH = "files_not_in_english"
    TABLE_LAYOUTS = "table_layouts"
    TO_REVIEW = "to_review"
    CONTACTS = "contacts"
    EMAIL_ADDRESSES = "email_addresses"
    PHONE_NUMBERS = "phone_numbers"
    OTHER_SELECTORS = "other_selectors"
    PERSON_NAMES = "person_names"
    ORGANIZATION_NAMES = "organization_names"
    PLACE_NAMES = "place_names"
    EMAIL_LINKS = "email_links"
    EMAILS_WITH_SIGNATURE = "emails_with_signature"
    EVENTS = "events"
    PHOTOS_WITH_LOCATION = "photos_with_location"
    FACES = "faces"
    IMAGES_WITH_FACES = "images_with_faces"
    FACES_WITH_SUGGESTION = "faces_with_suggestion"
    KNOWN_PEOPLE = "known_people"
    GROUPED_PEOPLE = "grouped_people"
    FACES_GROUPED = "faces_grouped"
    PLATES = "plates"
    IDENTITY_DOCUMENTS = "identity_documents"
    IDENTITY_DOCUMENTS_VERIFIED = "identity_documents_verified"
    EMBLEMS = "emblems"
    EMBLEMS_WITH_SUGGESTION = "emblems_with_suggestion"
    SUGGESTED_OWNERS = "suggested_owners"
    SUMMARIES = "summaries"
    TRANSLATIONS = "translations"
    PEOPLE = "people"
    ORGANIZATIONS = "organizations"
    PLACES = "places"


class StepFinding(BaseModel):
    """One count of what a step has found in its dataset."""

    kind: FindingKind
    count: int
    total: int | None = Field(default=None, description="Out of how many it looked at, where a share says something")


class StepProcess(BaseModel):
    """Where a step runs: find it with `ps`, read it with `tail -f <log>` on that host."""

    host: str = Field(description="Host the step runs on")
    worker_pid: int = Field(description="The `cipher worker` that claimed it")
    pid: int = Field(description="The step's own process (its process group leader)")
    log: str = Field(description="Its log file on that host")
    gpu: str | None = Field(default=None, description="GPU index it was given")


class PlanRun(BaseModel):
    """One step of a plan: one `enrichment_run` row."""

    id: str = Field(description="Unique identifier")
    step_type: EnumStr = Field(description="An analytic (text_extraction, ...), staging, or a follow-up step")
    command: str = Field(description="The `cipher` command it runs")
    status: RunStatus
    position: int = Field(description="Order within the plan")
    pool: StepPool
    services: list[RunService] = Field(default_factory=list)
    depends_on: list[EnumStr] = Field(default_factory=list, description="Steps that must end first, however they end")
    requires: list[EnumStr] = Field(
        default_factory=list, description="Those of `depends_on` that must complete: without them it can't run"
    )
    parameters: dict[str, Any] = Field(
        default_factory=dict, description="The step's options, as on the request form and the cipher command"
    )
    worker: str | None = Field(default=None, description="host:pid that ran it")
    process: StepProcess | None = Field(default=None)
    unit: str | None = Field(default=None, description="What the step counts (files, chunks, images, ...)")
    unit_count: int = Field(default=0, description="How many units it has to process")
    progress: dict | None = Field(default=None, description="The step's live progress, per stage")
    findings: list[StepFinding] | None = Field(
        default=None, description="What its dataset held of what it looks for, when it completed"
    )
    error_message: str | None = Field(default=None, description="Why it failed")
    log_tail: str | None = Field(default=None, description="The last lines the step printed, refreshed while it runs")
    date_heartbeat: datetime | None = Field(default=None, description="Last time its worker reported in")
    date_started: datetime | None = Field(default=None, description="When it started")
    date_completed: datetime | None = Field(default=None, description="When it finished")
    duration_seconds: float | None = Field(default=None, description="Time its files took, once it was up to speed")
    startup_seconds: float | None = Field(
        default=None, description="Loading its models and getting up to speed, on top of `duration_seconds`"
    )
    ran_on: CodeVersion | None = Field(default=None)
    is_version_mismatch: bool = Field(default=False, description="Ran on a different commit than approved")

    @field_serializer("progress")
    def _camel_progress(self, progress: dict | None, info: SerializationInfo) -> dict | None:
        if progress is None or not info.by_alias:
            return progress
        large = progress.get("large")
        return camelize_keys(progress) | (
            {"large": LargeFiles.model_validate(large).model_dump(mode="json", by_alias=True)} if large else {}
        )


class RunPlan(BaseModel):
    """A plan and its steps, in order."""

    plan_id: str
    dataset_id: str = Field(description="Dataset this belongs to")
    status: RunStatus = Field(description="Derived from the steps")
    note: str | None = Field(default=None)
    filetype_selection: FiletypeSelection | None = Field(
        default=None, description="The files every step was limited to"
    )
    queued_by_name: str | None = Field(default=None)
    approved_on: CodeVersion | None = Field(default=None, description="The commit it was queued on")
    date_created: datetime = Field(description="When the record was created")
    date_approved: datetime | None = Field(default=None)
    steps: list[PlanRun] = Field(default_factory=list)


def plan_status(statuses: list[RunStatus]) -> RunStatus:
    """One status for a plan from its steps' statuses."""
    present = set(statuses)
    for status in (RunStatus.CANCELLING, RunStatus.RUNNING):
        if status in present:
            return status
    if RunStatus.QUEUED in present:
        return RunStatus.QUEUED
    for status in (RunStatus.FAILED, RunStatus.STOPPED, RunStatus.CANCELLED):
        if status in present:
            return status
    return RunStatus.COMPLETED


def plan_order(step_type: str) -> int:
    """Position of a step type in pipeline order."""
    return STEP_ORDER.index(step_type) if step_type in STEP_ORDER else len(STEP_ORDER)


def plan_step_rows(steps: list[PlanStep]) -> list[dict]:
    """Steps in pipeline order with their pool, services and the planned steps each waits for."""
    planned = {step.step_type for step in steps}
    rows = []
    for position, step in enumerate(sorted(steps, key=lambda step: plan_order(step.step_type))):
        requirements = step_requirements(step.step_type, step.parameters)
        rows.append(
            {
                "step_type": step.step_type,
                "parameters": step.parameters,
                "pool": requirements.pool.value,
                "services": [service.value for service in requirements.services],
                "depends_on": step_dependencies(step.step_type, planned, step.parameters),
                "position": position,
            }
        )
    return rows
