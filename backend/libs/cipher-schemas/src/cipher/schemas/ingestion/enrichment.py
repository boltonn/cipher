from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from pydantic import Field, model_validator

from cipher.schemas._base.base import BaseModel, StrEnum


class EnrichmentType(StrEnum):
    ARCHIVE_EXTRACTION = "archive_extraction"
    IMAGE_EXTRACTION = "image_extraction"
    IMAGE_EMBEDDING = "image_embedding"
    EXIF_LOCATION = "exif_location"
    CONTACT_EXTRACTION = "contact_extraction"
    FACE_DETECTION = "face_detection"
    FACE_MATCHING = "face_matching"
    FACE_CLUSTERING = "face_clustering"
    PLATE_DETECTION = "plate_detection"
    EMBLEM_DETECTION = "emblem_detection"
    EMBLEM_MATCHING = "emblem_matching"
    IDENTITY_DOCUMENT = "identity_document"
    TEXT_EXTRACTION = "text_extraction"
    OCR = "ocr"
    TEXT_EMBEDDING = "text_embedding"
    SELECTOR_EXTRACTION = "selector_extraction"
    ENTITY_EXTRACTION = "entity_extraction"
    RELATIONSHIP_EXTRACTION = "relationship_extraction"
    EVENT_EXTRACTION = "event_extraction"
    SIGNATURE_EXTRACTION = "signature_extraction"
    TABLE_EXTRACTION = "table_extraction"
    TEXT_SUMMARIZATION = "text_summarization"
    LANGUAGE_DETECTION = "language_detection"
    TRANSLATION = "translation"


# Hard prerequisites: an enrichment reads rows a prior enrichment produces and
# yields nothing without it (e.g. `entity_extraction` reads `ExtractedText`, so
# `text_extraction` must run first). Detectors that stub their own upstream rows
# on demand -- `exif_location`, `face_detection`, `image_embedding` -- need nothing per file.
# `archive_extraction` is dataset-level: it creates the files inside archives (and decodes
# compressed ones), so every analytic that reads files directly runs after it.
# This map is the single source of truth: `docs/pipeline.md` and
# `GET /enrichments/config` are derived from it. Types absent from the dict have
# no prerequisites.
ENRICHMENT_DEPENDENCIES: dict[EnrichmentType, tuple[EnrichmentType, ...]] = {
    EnrichmentType.TEXT_EXTRACTION: (EnrichmentType.ARCHIVE_EXTRACTION,),
    # Images inside documents become files; documents attached to emails exist once emails are read.
    EnrichmentType.IMAGE_EXTRACTION: (EnrichmentType.TEXT_EXTRACTION,),
    EnrichmentType.IMAGE_EMBEDDING: (EnrichmentType.ARCHIVE_EXTRACTION,),
    EnrichmentType.EXIF_LOCATION: (EnrichmentType.ARCHIVE_EXTRACTION,),
    EnrichmentType.FACE_DETECTION: (EnrichmentType.ARCHIVE_EXTRACTION,),
    EnrichmentType.PLATE_DETECTION: (EnrichmentType.ARCHIVE_EXTRACTION,),
    # Candidates are the images whose embedding looks like one; text (an MRZ or document words) adds more.
    EnrichmentType.IDENTITY_DOCUMENT: (EnrichmentType.IMAGE_EMBEDDING,),
    EnrichmentType.CONTACT_EXTRACTION: (EnrichmentType.ARCHIVE_EXTRACTION,),
    EnrichmentType.TABLE_EXTRACTION: (EnrichmentType.ARCHIVE_EXTRACTION,),
    # PDFs only: OCR merges scanned pages into the xberg extraction (images need nothing).
    EnrichmentType.OCR: (EnrichmentType.TEXT_EXTRACTION,),
    EnrichmentType.TEXT_EMBEDDING: (EnrichmentType.TEXT_EXTRACTION,),
    EnrichmentType.SELECTOR_EXTRACTION: (EnrichmentType.TEXT_EXTRACTION,),
    EnrichmentType.ENTITY_EXTRACTION: (EnrichmentType.TEXT_EXTRACTION,),
    EnrichmentType.SIGNATURE_EXTRACTION: (EnrichmentType.TEXT_EXTRACTION,),
    # It links email addresses, so it needs those and no names.
    EnrichmentType.RELATIONSHIP_EXTRACTION: (EnrichmentType.SELECTOR_EXTRACTION,),
    EnrichmentType.FACE_MATCHING: (EnrichmentType.FACE_DETECTION,),
    # Emblems are found among embedded images (CLIP scores), then owners proposed for them.
    EnrichmentType.EMBLEM_DETECTION: (EnrichmentType.IMAGE_EMBEDDING,),
    EnrichmentType.EMBLEM_MATCHING: (EnrichmentType.EMBLEM_DETECTION,),
    EnrichmentType.FACE_CLUSTERING: (EnrichmentType.FACE_DETECTION,),
    # Language is detected per chunk, so chunks must exist; translation only sends non-English text.
    EnrichmentType.LANGUAGE_DETECTION: (EnrichmentType.TEXT_EMBEDDING,),
    EnrichmentType.TRANSLATION: (EnrichmentType.LANGUAGE_DETECTION,),
}

# Order without requirement: when both are planned, the key waits for these, but choosing the key never
# adds them. Files attached to emails exist once text extraction has read the emails. Image steps cover the
# images inside documents only when image extraction runs first, OCR reads
# the images whose embeddings look like text, and the text it finds is only read by steps that start after it
# (`step_dependencies` skips that wait for a step set to read neither PDFs nor images).
ENRICHMENT_RUNS_AFTER: dict[EnrichmentType, tuple[EnrichmentType, ...]] = {
    **{
        file_step: (EnrichmentType.TEXT_EXTRACTION,)
        for file_step in (
            EnrichmentType.EXIF_LOCATION,
            EnrichmentType.CONTACT_EXTRACTION,
            EnrichmentType.TABLE_EXTRACTION,
        )
    },
    **{
        image_step: (EnrichmentType.TEXT_EXTRACTION, EnrichmentType.IMAGE_EXTRACTION)
        for image_step in (
            EnrichmentType.IMAGE_EMBEDDING,
            EnrichmentType.FACE_DETECTION,
            EnrichmentType.PLATE_DETECTION,
        )
    },
    EnrichmentType.OCR: (EnrichmentType.IMAGE_EMBEDDING,),
    **{
        text_step: (EnrichmentType.OCR,)
        for text_step in (
            EnrichmentType.TEXT_EMBEDDING,
            EnrichmentType.SELECTOR_EXTRACTION,
            EnrichmentType.ENTITY_EXTRACTION,
            EnrichmentType.EVENT_EXTRACTION,
            EnrichmentType.TEXT_SUMMARIZATION,
        )
    },
    # Scanned PDFs that hold one are only found by the text OCR reads in them.
    EnrichmentType.IDENTITY_DOCUMENT: (EnrichmentType.OCR,),
    # Owners by name need the organizations that text mentions.
    EnrichmentType.EMBLEM_MATCHING: (EnrichmentType.ENTITY_EXTRACTION,),
}


# Enrichments that read `ExtractedText.content` but aren't listed above as needing text extraction:
# events also parse `.ics` files directly, summaries cover mapped tables too, and identity documents are picked
# by their look as well as their text.
TEXT_READERS: frozenset[EnrichmentType] = frozenset(
    {EnrichmentType.EVENT_EXTRACTION, EnrichmentType.TEXT_SUMMARIZATION, EnrichmentType.IDENTITY_DOCUMENT}
)

# Produce text rather than read it: a change to the text is what they would cause, not undo.
TEXT_PRODUCERS: frozenset[EnrichmentType] = frozenset({EnrichmentType.TEXT_EXTRACTION, EnrichmentType.OCR})

# Produce files: they may wait for text extraction (it saves an email's attachments) but read no text.
FILE_PRODUCERS: frozenset[EnrichmentType] = frozenset(
    {EnrichmentType.ARCHIVE_EXTRACTION, EnrichmentType.IMAGE_EXTRACTION}
)


def affected_by_text_change() -> frozenset[EnrichmentType]:
    """Every enrichment whose output follows from a file's text, directly or through another one's output."""
    affected = set(TEXT_READERS) | {
        enrichment_type
        for enrichment_type, prerequisites in ENRICHMENT_DEPENDENCIES.items()
        if TEXT_PRODUCERS.intersection(prerequisites)
    }
    affected -= TEXT_PRODUCERS | FILE_PRODUCERS
    while grown := {
        enrichment_type
        for enrichment_type, prerequisites in ENRICHMENT_DEPENDENCIES.items()
        if affected.intersection(prerequisites) and enrichment_type not in affected
    }:
        affected |= grown
    return frozenset(affected)


# Which filetype groups each text analytic reads by default. Tables (`table`) are left out:
# `cipher map-tables` maps them column by column, so running these over their flattened text
# mostly double-counts. Every one of these takes a `filetype_groups` parameter to add them.
# Text extraction: documents + emails (images get text from OCR, not here).
DEFAULT_FILETYPE_GROUPS: dict[EnrichmentType, tuple[str, ...]] = {
    EnrichmentType.TEXT_EXTRACTION: ("document", "email"),
    EnrichmentType.TEXT_EMBEDDING: ("document", "email", "image"),
    EnrichmentType.SELECTOR_EXTRACTION: ("document", "email", "image"),
    EnrichmentType.ENTITY_EXTRACTION: ("document", "email", "image"),
    # Opt-in (an LLM call per file): tables are summarized from their sample + column mapping, code from its source.
    EnrichmentType.TEXT_SUMMARIZATION: ("document", "email", "image", "table", "code"),
    EnrichmentType.LANGUAGE_DETECTION: ("document", "email", "image"),
    # Opt-in (GPU model): only text detected as non-English is sent.
    EnrichmentType.TRANSLATION: ("document", "email", "image"),
}


class FiletypeSelection(BaseModel):
    """Which files a step reads: whole filetype groups, minus single filetypes, plus filetypes of other groups."""

    filetype_groups: list[str] = Field(default=[], description="Filetype groups read whole")
    filetypes: list[str] = Field(default=[], description="Single filetypes read from groups not in filetype_groups")
    exclude_filetypes: list[str] = Field(default=[], description="Filetypes skipped inside filetype_groups")

    @classmethod
    def from_options(
        cls,
        *,
        defaults: Iterable[str],
        filetype_groups: Iterable[str] = (),
        exclude_filetype_groups: Iterable[str] = (),
        filetypes: Iterable[str] = (),
        exclude_filetypes: Iterable[str] = (),
    ) -> "FiletypeSelection":
        """The selection a step's options make: `filetype_groups` replaces `defaults`, then the excludes apply.

        Raises:
            ValueError: a group both read and excluded, or excluding a group that isn't read.
        """
        chosen, dropped = list(filetype_groups) or list(defaults), set(exclude_filetype_groups)
        if both := sorted(dropped & set(filetype_groups)):
            raise ValueError(f"Filetype group both included and excluded: {', '.join(both)}")
        if unread := sorted(dropped - set(chosen)):
            raise ValueError(
                f"Excluding {', '.join(unread)} does nothing: the groups read are {', '.join(chosen) or 'none'}"
            )
        return cls(
            filetype_groups=[group for group in chosen if group not in dropped],
            filetypes=list(filetypes),
            exclude_filetypes=list(exclude_filetypes),
        )

    @model_validator(mode="after")
    def _consistent(self) -> "FiletypeSelection":
        if both := sorted(set(self.filetypes) & set(self.exclude_filetypes)):
            raise ValueError(f"Filetype both included and excluded: {', '.join(both)}")
        if not (self.filetype_groups or self.filetypes):
            raise ValueError("No filetype group or filetype selected")
        return self

    def check(self, group_of: Mapping[str, str]) -> list[str]:
        """Raise on a filetype included or excluded to no effect; return the filetypes `group_of` doesn't know.

        Args:
            group_of: Each known filetype's group (the filetyper registry, or a dataset's own files).

        Raises:
            ValueError: a filetype whose group is already read whole, or an excluded one whose group isn't read.
        """
        problems = [
            f"{filetype} is already read with the {group_of[filetype]} group"
            for filetype in self.filetypes
            if group_of.get(filetype) in self.filetype_groups
        ] + [
            f"excluding {filetype} does nothing: its group {group_of[filetype]} isn't read"
            for filetype in self.exclude_filetypes
            if filetype in group_of and group_of[filetype] not in self.filetype_groups
        ]
        if problems:
            raise ValueError("; ".join(problems))
        return [filetype for filetype in (*self.filetypes, *self.exclude_filetypes) if filetype not in group_of]

    def reads(self, filetype: str, *, group: str) -> bool:
        """Whether files of this filetype are read."""
        return filetype not in self.exclude_filetypes if group in self.filetype_groups else filetype in self.filetypes

    def groups_to_read(self, group_of: Mapping[str, str]) -> list[str]:
        """The selected groups, then the groups of single filetypes read from other groups."""
        extra = (group_of[filetype] for filetype in self.filetypes if filetype in group_of)
        return list(dict.fromkeys([*self.filetype_groups, *extra]))

    def check_reads(self, filetypes: Iterable[str], *, group_of: Mapping[str, str]) -> list[str]:
        """Raise on a filetype that isn't read; return the ones `group_of` doesn't know."""
        asked = list(filetypes)
        if unread := [t for t in asked if t in group_of and not self.reads(t, group=group_of[t])]:
            raise ValueError(f"it can't read {', '.join(unread)}")
        return [filetype for filetype in asked if filetype not in group_of]

    def limited_to(self, filetypes: Iterable[str] = (), *, without: Iterable[str] = ()) -> "FiletypeSelection":
        """Only these filetypes of the ones read (all when none are given), without the ones to skip.

        Raises:
            ValueError: nothing is left.
        """
        only, skipped = list(filetypes), set(without)
        return FiletypeSelection(
            filetype_groups=[] if only else self.filetype_groups,
            filetypes=[filetype for filetype in only or self.filetypes if filetype not in skipped],
            exclude_filetypes=[] if only else sorted(skipped - set(self.filetypes)),
        )

    def narrowed_by(
        self, before: "FiletypeSelection | None", *, group_of: Mapping[str, str], offered: Iterable[str] | None = None
    ) -> "FiletypeSelection | None":
        """What is left of this selection without the files `before` leaves out; None when nothing is.

        Args:
            before: The files an earlier step read (None: not one), or that the whole plan is limited to.
            group_of: Each known filetype's group.
            offered: The groups `before` is chosen from (every group when omitted). One of them it doesn't read was
                left out on purpose; what isn't among them was never its to read, so it stays.
        """
        whole, single, excluded = (
            (before.filetype_groups, before.filetypes, before.exclude_filetypes) if before else ([], [], [])
        )

        def is_left_out(group: str | None) -> bool:
            return group not in whole and (offered is None or group in offered)

        groups = [group for group in self.filetype_groups if not is_left_out(group)]
        kept = [t for t in self.filetypes if not is_left_out(group_of.get(t)) and t not in excluded]
        kept += [t for t in single if is_left_out(group_of.get(t)) and self.reads(t, group=group_of.get(t, ""))]
        if not (groups or kept):
            return None
        excluded = [t for t in (*self.exclude_filetypes, *excluded) if group_of.get(t) in groups]
        return FiletypeSelection(
            filetype_groups=groups,
            filetypes=list(dict.fromkeys(kept)),
            exclude_filetypes=list(dict.fromkeys(excluded)),
        )

    def joined_with(self, other: "FiletypeSelection", *, group_of: Mapping[str, str]) -> "FiletypeSelection":
        """The files either selection reads."""
        groups = list(dict.fromkeys([*self.filetype_groups, *other.filetype_groups]))
        singles = [t for t in (*self.filetypes, *other.filetypes) if group_of.get(t) not in groups]
        excluded = [
            t
            for t in (*self.exclude_filetypes, *other.exclude_filetypes)
            if not any(files.reads(t, group=group_of.get(t, "")) for files in (self, other))
        ]
        return FiletypeSelection(
            filetype_groups=groups,
            filetypes=list(dict.fromkeys(singles)),
            exclude_filetypes=list(dict.fromkeys(excluded)),
        )


_IMAGES = FiletypeSelection(filetype_groups=["image"])
_IMAGES_AND_PDFS = FiletypeSelection(
    filetypes=["pdf", "bmp", "gif", "heif", "jp2", "jpeg", "png", "psd", "qoi", "tga", "tiff", "webp"]
)
_EMAILS = FiletypeSelection(filetype_groups=["email"])

# What every other analytic can read, or works from the results of. The ones that take `filetypes` and
# `exclude_filetypes` read some of these; `tests/test_run_plan.py` holds the lists in step with the readers.
READABLE_FILES: dict[EnrichmentType, FiletypeSelection] = {
    # The group also holds non-containers (onnx, npy, ...) the analytic leaves alone.
    EnrichmentType.ARCHIVE_EXTRACTION: FiletypeSelection(filetype_groups=["archive"]),
    EnrichmentType.IMAGE_EXTRACTION: FiletypeSelection(
        filetypes=["pdf", "doc", "docx", "dotx", "odt", "ppt", "pptx", "odp", "xls", "xlsb", "xlsx", "ods"]
    ),
    EnrichmentType.OCR: _IMAGES_AND_PDFS,
    EnrichmentType.IDENTITY_DOCUMENT: _IMAGES_AND_PDFS,
    EnrichmentType.IMAGE_EMBEDDING: _IMAGES,
    EnrichmentType.EXIF_LOCATION: _IMAGES,
    EnrichmentType.FACE_DETECTION: _IMAGES,
    EnrichmentType.FACE_MATCHING: _IMAGES,
    EnrichmentType.FACE_CLUSTERING: _IMAGES,
    EnrichmentType.PLATE_DETECTION: _IMAGES,
    EnrichmentType.EMBLEM_DETECTION: _IMAGES,
    EnrichmentType.EMBLEM_MATCHING: _IMAGES,
    EnrichmentType.TABLE_EXTRACTION: FiletypeSelection(
        filetypes=["csv", "tsv", "xls", "xlsb", "xlsx", "ods", "parquet", "json", "jsonl"]
    ),
    EnrichmentType.CONTACT_EXTRACTION: FiletypeSelection(filetype_groups=["contact"]),
    EnrichmentType.SIGNATURE_EXTRACTION: _EMAILS,
    EnrichmentType.RELATIONSHIP_EXTRACTION: _EMAILS,
}


# Groups whose files are text-bearing by nature; any other group's files are queued for a text
# analytic only when they actually have extracted text (OCR'd images, opted-in tables).
TEXT_NATIVE_GROUPS: frozenset[str] = frozenset({"document", "email"})

READ_LAST_BYTES = 16 * 1024 * 1024
"""Staging can leave a file from this size for after the analytics, if none of them reads it (`is_read_last`)."""

# `text` is only read when asked for (its types can be added to a text analytic), so it isn't left either.
_READABLE_GROUPS: frozenset[str] = frozenset(
    {
        "text",
        *(group for groups in DEFAULT_FILETYPE_GROUPS.values() for group in groups),
        *(group for files in READABLE_FILES.values() for group in files.filetype_groups),
    }
)


def is_read_last(*, filetype_group: str, size: int) -> bool:
    """Whether a file is large and of a kind no analytic reads, such as a video."""
    return size >= READ_LAST_BYTES and filetype_group not in _READABLE_GROUPS


def enrichment_prerequisites(enrichment_type: EnrichmentType) -> list[EnrichmentType]:
    """Every enrichment that must complete before `enrichment_type`, transitively.

    Dependency-ordered: each entry precedes anything that depends on it. The
    requested type itself is not included.
    """
    ordered: list[EnrichmentType] = []
    seen: set[EnrichmentType] = set()

    def visit(current: EnrichmentType) -> None:
        for dep in ENRICHMENT_DEPENDENCIES.get(current, ()):
            if dep not in seen:
                seen.add(dep)
                visit(dep)
                ordered.append(dep)

    visit(enrichment_type)
    return ordered


def resolve_enrichment_order(types: Iterable[EnrichmentType]) -> list[EnrichmentType]:
    """`types` plus all their transitive prerequisites, deduped, each prerequisite first."""
    result: list[EnrichmentType] = []
    seen: set[EnrichmentType] = set()

    def add(current: EnrichmentType) -> None:
        if current in seen:
            return
        for dep in ENRICHMENT_DEPENDENCIES.get(current, ()):
            add(dep)
        seen.add(current)
        result.append(current)

    for enrichment_type in types:
        add(enrichment_type)
    return result


class ProcessingStatus(StrEnum):
    """Processing status."""

    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class EnrichableType(StrEnum):
    """Types of resources that can be enriched."""

    FILE = "file"
    CONTACT = "contact"
    IMAGE = "image"
    FACE = "face"


class EnrichmentBase(BaseModel):
    """Base enrichment schema."""

    enrichable_type: EnrichableType
    enrichable_id: str
    enrichment_type: EnrichmentType
    status: ProcessingStatus = ProcessingStatus.PENDING
    error_message: str | None = None
    retry_count: int = 0


class EnrichmentCreate(EnrichmentBase):
    """Enrichment creation schema."""

    pass


class EnrichmentUpdate(BaseModel):
    """Enrichment update schema."""

    status: ProcessingStatus | None = None
    date_started: datetime | None = None
    date_completed: datetime | None = None
    error_message: str | None = None
    retry_count: int | None = None


class Enrichment(EnrichmentBase):
    """Enrichment model for API responses."""

    id: str = Field(description="Unique identifier")
    date_started: datetime | None = None
    date_completed: datetime | None = None
    date_created: datetime = Field(description="When the record was created")
    date_updated: datetime = Field(description="When the record was last changed")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "123e4567-e89b-12d3-a456-426614174000",
                "enrichable_type": "file",
                "enrichable_id": "123e4567-e89b-12d3-a456-426614174001",
                "enrichment_type": "image_embedding",
                "status": "completed",
                "date_started": "2024-01-01T12:00:00Z",
                "date_completed": "2024-01-01T12:00:05Z",
                "date_created": "2024-01-01T11:59:00Z",
                "date_updated": "2024-01-01T12:00:05Z",
            }
        },
    }


class EnrichmentStageProgress(BaseModel):
    """One pass of a multi-pass analytic, e.g. event extraction's gate and then its LLM read."""

    name: str
    label: str
    total: int
    completed: int
    skipped: int = Field(default=0, description="Filtered out by this pass")
    failed: int = Field(default=0)
    skip_reasons: dict[str, int] = Field(default_factory=dict, description="Why rows were filtered out -> count")


# `enrichment_run.enrichment_type` of the entity-resolution sweep (`cipher resolve-entities`)
RESOLUTION_RUN = "entity_resolution"


class SweepStep(BaseModel):
    """One step of a dataset-wide sweep (entity resolution), as it reports its own progress."""

    name: str
    label: str
    done: int = 0
    total: int = 0
    status: str = Field(default="pending", description="pending | running | completed")


class MergeRuleCount(BaseModel):
    """How one automatic-merge rule has fared on a dataset: name groups it merged, and how many a person unmerged."""

    rule: str = Field(description="The rule, as recorded on the merge (`same name, middle names agree`)")
    merged: int = Field(description="Name groups it merged that are still merged")
    unmerged: int = Field(description="Name groups it merged that a person unmerged")


class SweepRun(BaseModel):
    """The latest run of a dataset-wide sweep: its status and each step's progress."""

    status: str = Field(description="running | completed | failed | stopped")
    date_started: datetime
    date_completed: datetime | None = None
    duration_seconds: float | None = None
    error_message: str | None = None
    steps: list[SweepStep] = Field(default_factory=list)
    merge_rules: list[MergeRuleCount] = Field(
        default_factory=list, description="Entity resolution only: each automatic-merge rule's merges and unmerges"
    )


class DatasetEnrichmentProgress(BaseModel):
    """Progress tracking for enrichments across a dataset."""

    dataset_id: str = Field(description="Dataset this belongs to")
    enrichment_type: EnrichmentType
    counts: dict[ProcessingStatus, int]
    total: int
    completed: int
    progress: float
    stages: list[EnrichmentStageProgress] = Field(
        default_factory=list, description="Per-pass progress when the analytic runs in passes"
    )
    skip_reasons: dict[str, int] = Field(default_factory=dict, description="Why rows were skipped -> count")
    date_last_run: datetime | None = Field(
        default=None, description="For dataset-wide passes without per-file rows: when the latest run started"
    )
    is_running: bool = Field(
        default=False,
        description="A worker is on it: the latest recorded run is still open or rows are mid-processing",
    )


class FailedEnrichment(BaseModel):
    """One failed enrichment row, joined to the file it ran against."""

    id: str = Field(description="Unique identifier")
    enrichable_id: str
    filename: str
    path: str
    uri: str
    filetype: str
    filetype_group: str
    mime_type: str
    size: int
    error_message: str | None = None
    retry_count: int = 0
    date_updated: datetime = Field(description="When the record was last changed")


class EnrichmentFailureReason(BaseModel):
    """A distinct error message and how many failures share it."""

    error_message: str | None = None
    count: int


class DatasetEnrichmentFailures(BaseModel):
    """Failed enrichments for one dataset + analytic: aggregate reasons plus rows."""

    dataset_id: str = Field(description="Dataset this belongs to")
    enrichment_type: EnrichmentType
    total: int
    returned: int
    reasons: list[EnrichmentFailureReason]
    items: list[FailedEnrichment]


@dataclass(frozen=True, slots=True)
class EnrichmentBatchItem:
    """Batch item for processing enrichments."""

    enrichment: Enrichment
    resource: dict  # The actual resource data (file, message, etc.)
