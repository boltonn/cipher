"""Rough wall-time estimates for enrichment passes over a staged dataset.

The staging milestone (files loaded + typed, so `filetype_group` / `size` are
known) fixes the file inventory. Given that inventory and a per-enrichment
throughput rate measured from prior `enrichment_run` rows on the same device
class, these pure functions estimate the remaining time per enrichment so a
triager can decide what is worth running. No run history means no estimate --
nothing is guessed.

Flow: `estimate_workload` (inventory -> eligible unit count) then `resolve_rate`
(measured seconds/unit) then `estimate_enrichment` (the two combined).
"""

import math
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from pydantic import Field

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas.identity.emblem import EMBLEM_TAG
from cipher.schemas.ingestion.dataset_request import (
    ANALYTIC_PARAM_MODELS,
    EmblemDetectionParams,
    EventExtractionParams,
    FiletypeParams,
    IdentityDocumentParams,
    OcrParams,
    TextEmbeddingParams,
    TextStepParams,
    _AnalyticParams,
)
from cipher.schemas.ingestion.enrichment import (
    READABLE_FILES,
    TEXT_NATIVE_GROUPS,
    EnrichmentType,
    FiletypeSelection,
    ProcessingStatus,
    enrichment_prerequisites,
)
from cipher.schemas.interaction.tag import HAS_TEXT_TAG, IDENTITY_DOCUMENT_TAG


class WorkUnit(StrEnum):
    """The thing an enrichment's runtime scales linearly with."""

    IMAGE = "image"
    FACE = "face"
    EMBLEM = "emblem"
    LLM_FILE = "llm_file"
    TABLE_ROW = "table_row"
    FILE = "file"
    PAGE = "page"
    NAME = "name"
    NODE = "node"


class RunDevice(StrEnum):
    """Inference device class a run executed on -- rates are keyed by it."""

    CPU = "cpu"
    CUDA = "cuda"
    MPS = "mps"
    NA = "na"


# Analytics whose CLI takes `--device`; every other analytic has a fixed device.
DEVICE_SELECTABLE: frozenset[EnrichmentType] = frozenset(
    {
        EnrichmentType.TEXT_EMBEDDING,
        EnrichmentType.IMAGE_EMBEDDING,
        EnrichmentType.FACE_DETECTION,
        EnrichmentType.PLATE_DETECTION,
    }
)
CPU_ONLY: frozenset[EnrichmentType] = frozenset({EnrichmentType.OCR})


def run_device(
    enrichment_type: EnrichmentType, accelerator: RunDevice = RunDevice.CUDA, params: dict | None = None
) -> RunDevice:
    """The device class an analytic actually runs on, matching what `record_run` stores.

    Args:
        enrichment_type: The analytic.
        accelerator: Device used by analytics that accept `--device`.
        params: The step's request parameters; OCR with `engine: indra` runs on CPU.

    Returns:
        `accelerator` for device-selectable analytics, CPU for CPU-only ones, else NA.
    """
    if enrichment_type in DEVICE_SELECTABLE:
        return accelerator
    if enrichment_type in CPU_ONLY:
        return RunDevice.CPU
    return RunDevice.NA


class EstimateConfidence(StrEnum):
    MEASURED = "measured"
    NONE = "none"


# ~bytes of extractable content per page -- used to apply a `maxPages` cap as a
# proportional byte cut. Matches the `benchmark-storage` note that ~35k chars
# approximates a 10-page OCR'd PDF.
BYTES_PER_PAGE = 3_500

MIN_SAMPLES_FOR_MEASURED = 1

TEXT_SIZED_STEPS: frozenset[EnrichmentType] = frozenset(
    {
        EnrichmentType.TEXT_EMBEDDING,
        EnrichmentType.SELECTOR_EXTRACTION,
        EnrichmentType.ENTITY_EXTRACTION,
        EnrichmentType.LANGUAGE_DETECTION,
    }
)
"""Steps whose time follows how much text there is, not how many files hold it."""

_NEEDS_TEXT = TEXT_SIZED_STEPS | {EnrichmentType.TRANSLATION}
"""Steps that skip an image, spreadsheet or source file until it has text (`queue_text_readers`)."""

ENGINE_OPTIONS: dict[EnrichmentType, str] = {
    EnrichmentType.ENTITY_EXTRACTION: "extractor",
    EnrichmentType.EVENT_EXTRACTION: "llm",
    EnrichmentType.EMBLEM_DETECTION: "read",
}
"""The option that decides which model a step runs: runs with another value say nothing about its speed."""

# Surfaced in the request wizard, roughly in pipeline order.
ESTIMATE_ORDER: tuple[EnrichmentType, ...] = (
    EnrichmentType.ARCHIVE_EXTRACTION,
    EnrichmentType.TEXT_EXTRACTION,
    EnrichmentType.IMAGE_EXTRACTION,
    EnrichmentType.IMAGE_EMBEDDING,
    EnrichmentType.OCR,
    EnrichmentType.TEXT_EMBEDDING,
    EnrichmentType.EXIF_LOCATION,
    EnrichmentType.FACE_DETECTION,
    EnrichmentType.FACE_MATCHING,
    EnrichmentType.FACE_CLUSTERING,
    EnrichmentType.PLATE_DETECTION,
    EnrichmentType.IDENTITY_DOCUMENT,
    EnrichmentType.EMBLEM_DETECTION,
    EnrichmentType.EMBLEM_MATCHING,
    EnrichmentType.CONTACT_EXTRACTION,
    EnrichmentType.SELECTOR_EXTRACTION,
    EnrichmentType.ENTITY_EXTRACTION,
    EnrichmentType.RELATIONSHIP_EXTRACTION,
    EnrichmentType.EVENT_EXTRACTION,
    EnrichmentType.SIGNATURE_EXTRACTION,
    EnrichmentType.TABLE_EXTRACTION,
    EnrichmentType.TEXT_SUMMARIZATION,
    EnrichmentType.LANGUAGE_DETECTION,
    EnrichmentType.TRANSLATION,
)

FINDING_SOURCES: dict[EnrichmentType, EnrichmentType] = {
    EnrichmentType.FACE_MATCHING: EnrichmentType.FACE_DETECTION,
    EnrichmentType.FACE_CLUSTERING: EnrichmentType.FACE_DETECTION,
    EnrichmentType.EMBLEM_MATCHING: EnrichmentType.EMBLEM_DETECTION,
}
"""Steps that go through what another step finds, not through files."""

_FINDING_WORDS = {EnrichmentType.FACE_DETECTION: "faces", EnrichmentType.EMBLEM_DETECTION: "emblems"}

SWEEP_STEPS: frozenset[EnrichmentType] = frozenset(
    {*FINDING_SOURCES, EnrichmentType.EMBLEM_DETECTION, EnrichmentType.TABLE_EXTRACTION}
)
"""Steps that keep no status per file: they are done until something newer than their last run turns up."""

CANDIDATE_STEPS = frozenset(
    {
        EnrichmentType.ARCHIVE_EXTRACTION,
        EnrichmentType.IMAGE_EXTRACTION,
        EnrichmentType.IDENTITY_DOCUMENT,
        EnrichmentType.EMBLEM_DETECTION,
    }
)
"""Steps whose file groups are an upper bound: they queue only real candidates, so once queued that count is the work."""

EXPECTED_FILETYPES = {"image": "png", "document": "docx", "table": "csv"}
"""Stand for the files still to be saved from emails and documents, whose filetypes aren't known before."""

_ATTACHMENT_SHARES = {"image": 0.62, "document": 0.29, "table": 0.01}
"""What emails held in the dataset `EstimateAssumptions` was measured on; the rest is read by few analytics."""

_EMBLEMS_PER_IMAGE = 0.8
"""Emblems found per image that looks like one, in the same dataset: some hold none, a page of logos several."""

# Anything not listed counts files (`WorkUnit.FILE`).
_UNIT: dict[EnrichmentType, WorkUnit] = {
    EnrichmentType.IMAGE_EMBEDDING: WorkUnit.IMAGE,
    EnrichmentType.EXIF_LOCATION: WorkUnit.IMAGE,
    EnrichmentType.FACE_DETECTION: WorkUnit.IMAGE,
    EnrichmentType.PLATE_DETECTION: WorkUnit.IMAGE,
    EnrichmentType.EMBLEM_DETECTION: WorkUnit.IMAGE,
    EnrichmentType.IDENTITY_DOCUMENT: WorkUnit.LLM_FILE,
    EnrichmentType.OCR: WorkUnit.PAGE,
    EnrichmentType.FACE_MATCHING: WorkUnit.FACE,
    EnrichmentType.FACE_CLUSTERING: WorkUnit.FACE,
    EnrichmentType.EMBLEM_MATCHING: WorkUnit.EMBLEM,
    EnrichmentType.SIGNATURE_EXTRACTION: WorkUnit.LLM_FILE,
    EnrichmentType.TEXT_SUMMARIZATION: WorkUnit.LLM_FILE,
    EnrichmentType.TRANSLATION: WorkUnit.LLM_FILE,
}


class EstimateAssumptions(BaseModel):
    """What files are taken to hold until the analytic that finds out has run, for the time of the ones after it.

    The defaults are what a dataset of 34,500 files held, mostly emails and what is attached to them
    (`docs/integration/run-findings-and-estimates.md` tells how they were measured).
    """

    emails_with_attachments: float = Field(default=0.05, ge=0.0, le=1.0, description="Share of emails with files")
    attachments_per_email: float = Field(default=2, ge=0.0, description="Files in each of those")
    documents_with_images: float = Field(default=0.45, ge=0.0, le=1.0, description="Share of documents with images")
    images_per_document: float = Field(default=6, ge=0.0, description="Images in each of those")
    images_with_text: float = Field(default=0.68, ge=0.0, le=1.0, description="Share of images OCR reads")
    identity_documents: float = Field(
        default=0.02, ge=0.0, le=1.0, description="Share of images and PDFs that look like an identity document"
    )
    images_with_emblem: float = Field(default=0.32, ge=0.0, le=1.0, description="Share of images that look like one")
    images_with_faces: float = Field(default=0.12, ge=0.0, le=1.0, description="Share of images that show a face")
    faces_per_image: float = Field(default=3, ge=0.0, description="Faces in each of those")


class SweepBacklog(BaseModel):
    """What a `SWEEP_STEPS` step would go through now."""

    count: int = Field(default=0, description="Faces or emblems not assigned to anyone; files for the others")
    is_new: bool = Field(default=True, description="Some of it is newer than the step's last completed run")


class TextSize(BaseModel):
    """How much text some files hold."""

    files: int
    bytes: int


class OcrPages(BaseModel):
    """What OCR has to read in a dataset, one page per image."""

    scanned: int = Field(default=0, description="PDF pages with no usable text layer (`image_pages`)")
    pages: int = Field(default=0, description="Every PDF page, scanned or not")
    images: int = Field(default=0, description="Images that may hold text; once OCR's are chosen, only those")
    read: int = Field(default=0, description="How many of them OCR has read")
    unread_pages: int = Field(
        default=0, description="Pages of PDFs whose text isn't extracted yet: any of them may be a scan"
    )
    uncounted_pdfs: int = Field(default=0, description="PDFs with neither their text extracted nor their pages counted")
    expected_images: int = Field(default=0, description="Of `images`, those assumed rather than counted")
    are_images_chosen: bool = Field(default=False, description="`images` are the ones OCR reads, not all of them")
    is_over: bool = Field(default=False, description="OCR has nothing left to read, or isn't going to run")

    @property
    def total(self) -> int:
        """Every page OCR might read."""
        return self.scanned + self.unread_pages + self.images


class CandidateCounts(BaseModel):
    """How many files look like what a step reads, by the scores earlier steps saved; null while some have none."""

    images_with_text: int | None = Field(default=None, description="Images OCR would read")
    identity_documents: int | None = Field(
        default=None, description="Images and PDFs that look like an identity document"
    )
    emblems: int | None = Field(default=None, description="Images that look like an emblem")


class EnrichmentWorkload(BaseModel):
    """The eligible slice of a dataset an enrichment would process."""

    enrichment_type: EnrichmentType
    unit: WorkUnit
    unit_count: int = 0
    byte_count: int = 0
    text_bytes: int | None = Field(
        default=None, description="Text to read, for steps timed by it; unknown until text is extracted"
    )
    certain_units: int | None = Field(
        default=None, description="Units sure to be processed, when `unit_count` is only the most it can be"
    )
    max_text_bytes: int | None = Field(default=None, description="`text_bytes` if every page left to OCR holds text")
    is_counted: bool = Field(default=True, description="False while the work can't be counted yet; `note` says why")
    assumed_units: int | None = Field(
        default=None, description="Units assumed while they can't be counted (`EstimateAssumptions`)"
    )
    expected_units: int = Field(
        default=0, description="Of `unit_count`, those that aren't there yet but assumed (`EstimateAssumptions`)"
    )
    has_files: bool = Field(default=True, description="False when the dataset holds nothing this could work on")
    new_units: int = Field(default=0, description="Units in files that earlier runs of it were set to leave out")
    estimable: bool = True
    note: str | None = None


class RateStat(BaseModel):
    """Measured seconds-per-unit percentiles for one (enrichment, device)."""

    enrichment_type: EnrichmentType
    device: RunDevice
    seconds_per_unit: float
    low_per_unit: float
    high_per_unit: float
    seconds_per_text_byte: float | None = Field(default=None, description="For steps timed by their text")
    startup_seconds: float = Field(default=0.0, description="Loading models before the first file")
    is_this_computer: bool = Field(default=True, description="Measured on this hardware, not only elsewhere")
    sample_size: int


class ResolvedRate(BaseModel):
    """The throughput an estimate is actually computed from."""

    enrichment_type: EnrichmentType
    device: RunDevice
    unit: WorkUnit
    seconds_per_unit: float
    low_per_unit: float
    high_per_unit: float
    seconds_per_text_byte: float | None = Field(default=None, description="For steps timed by their text")
    startup_seconds: float = Field(default=0.0, description="Loading models before the first file")
    is_this_computer: bool = Field(default=True, description="Measured on this hardware, not only elsewhere")
    sample_size: int


class EnrichmentEstimate(BaseModel):
    """A rough wall-time estimate for one enrichment over one dataset."""

    enrichment_type: EnrichmentType
    device: RunDevice = RunDevice.NA
    eligible: EnrichmentWorkload
    estimate_seconds: float | None = None
    low_seconds: float | None = None
    high_seconds: float | None = None
    startup_seconds: float | None = Field(
        default=None, description="Of these, loading its models: takes this long however little there is to read"
    )
    confidence: EstimateConfidence = EstimateConfidence.NONE
    is_this_computer: bool = Field(default=True, description="No speed was taken from another computer")
    basis: str
    prerequisites: list[EnrichmentType] = Field(default_factory=list)
    progress: float = 0.0
    filetype_selection: FiletypeSelection | None = Field(
        default=None, description="The files it would read, less what the plan and `left_out_by` leave out"
    )
    left_out_by: list[EnrichmentType] = Field(
        default_factory=list, description="Analytics it builds on that don't read some of the files it is set to"
    )


class DatasetEnrichmentEstimates(BaseModel):
    """Per-enrichment estimates for one dataset, each on the device it runs on."""

    dataset_id: str = Field(description="Dataset this belongs to")
    is_staged: bool
    accelerator: RunDevice
    date_generated: datetime
    items: list[EnrichmentEstimate]


def _options(enrichment_type: EnrichmentType, params: dict[str, Any] | None) -> _AnalyticParams | None:
    model = ANALYTIC_PARAM_MODELS.get(enrichment_type)
    return model.model_validate(params or {}) if model else None


def engine_option(enrichment_type: EnrichmentType, params: dict[str, Any] | None = None) -> str | bool | None:
    """The value of a step's `ENGINE_OPTIONS` option; None for a step without one."""
    name = ENGINE_OPTIONS.get(enrichment_type)
    return getattr(_options(enrichment_type, params), name) if name else None


def candidate_scores(params_by_type: Mapping[EnrichmentType, dict[str, Any]] | None = None) -> dict[str, float]:
    """The score an image needs per tag, from the options of the step that reads images with it."""
    params = params_by_type or {}
    return {
        HAS_TEXT_TAG: OcrParams.model_validate(params.get(EnrichmentType.OCR, {})).clip_threshold,
        IDENTITY_DOCUMENT_TAG: IdentityDocumentParams.model_validate(
            params.get(EnrichmentType.IDENTITY_DOCUMENT, {})
        ).clip_threshold,
        EMBLEM_TAG: EmblemDetectionParams.model_validate(params.get(EnrichmentType.EMBLEM_DETECTION, {})).threshold,
    }


def work_unit(enrichment_type: EnrichmentType, params: dict[str, Any] | None = None) -> WorkUnit:
    """What an analytic's measured rate is per (runs recorded in another unit aren't comparable)."""
    if engine_option(enrichment_type, params) in ("llm", True) and enrichment_type not in _UNIT:
        return WorkUnit.LLM_FILE
    return _UNIT.get(enrichment_type, WorkUnit.FILE)


def files_to_read(enrichment_type: EnrichmentType, params: dict[str, Any] | None = None) -> FiletypeSelection:
    """The files a step reads, or builds on the results of, with these options (its defaults when omitted)."""
    options = _options(enrichment_type, params)
    if isinstance(options, TextStepParams):
        return options.selection()
    if isinstance(options, EventExtractionParams):
        groups = ["email", *(["document"] if options.docs else [])] if options.llm else []
        return FiletypeSelection(filetype_groups=groups, filetypes=["ics"])
    if isinstance(options, FiletypeParams):
        return READABLE_FILES[enrichment_type].limited_to(options.filetypes, without=options.exclude_filetypes)
    return READABLE_FILES[enrichment_type]


def files_to_come(
    inventory: Mapping[str, Any],
    *,
    files: Mapping[EnrichmentType, FiletypeSelection],
    stats: Mapping[EnrichmentType, Mapping[ProcessingStatus, int]],
    assumptions: EstimateAssumptions,
) -> dict[str, Any]:
    """An inventory of the files other steps are still to save: attachments of emails, and images inside documents.

    Args:
        inventory: The dataset's files per filetype group.
        files: What each step is going to read; leave out text or image extraction when it isn't going to run.
        stats: How far each step is, per status, once it has started.
        assumptions: How many files each email and document holds.
    """
    counts: Counter[str] = Counter()
    if texts := files.get(EnrichmentType.TEXT_EXTRACTION):
        emails, _ = _count_files({group: held for group, held in inventory.items() if group == "email"}, texts)
        left = emails.total() * _share_left(stats.get(EnrichmentType.TEXT_EXTRACTION))
        attached = left * assumptions.emails_with_attachments * assumptions.attachments_per_email
        counts.update({group: math.ceil(attached * share) for group, share in _ATTACHMENT_SHARES.items()})
    if documents := files.get(EnrichmentType.IMAGE_EXTRACTION):
        held, _ = _count_files(inventory, documents)
        left = held.total() * _share_left(stats.get(EnrichmentType.IMAGE_EXTRACTION)) + counts["document"]
        counts["image"] += math.ceil(left * assumptions.documents_with_images * assumptions.images_per_document)
    return {
        group: {"count": count, "size_bytes": 0, "extensions": {EXPECTED_FILETYPES[group]: count}}
        for group, count in counts.items()
        if count
    }


def _share_left(counts: Mapping[ProcessingStatus, int] | None) -> float:
    if not counts or not (total := sum(counts.values())):
        return 1.0
    return sum(counts.get(status, 0) for status in (ProcessingStatus.PENDING, ProcessingStatus.PROCESSING)) / total


def with_expected(inventory: Mapping[str, Any], expected: Mapping[str, Any]) -> dict[str, Any]:
    """The inventory with the files of `files_to_come` too, taken to be as large as the others of their group."""
    merged = dict(inventory)
    for group, more in expected.items():
        held = merged.get(group, {"count": 0, "size_bytes": 0, "extensions": {}})
        merged[group] = {
            **held,
            "count": held["count"] + more["count"],
            "size_bytes": round(held["size_bytes"] * (1 + more["count"] / held["count"])) if held["count"] else 0,
            "extensions": dict(Counter(held.get("extensions") or {}) + Counter(more["extensions"])),
        }
    return merged


def _count_files(
    inventory: Mapping[str, Any],
    selection: FiletypeSelection,
    *,
    with_text: Mapping[str, TextSize] | None = None,
    unless_read_by: FiletypeSelection | None = None,
) -> tuple[Counter[str], int]:
    """How many files of each filetype are selected, and their bytes.

    Args:
        inventory: `get_dataset_inventory`'s files per filetype group, and per filetype in it (`extensions`).
        selection: The files to count.
        with_text: For a step that needs text: what is extracted so far. Files outside `TEXT_NATIVE_GROUPS` count
            only once they have some.
        unless_read_by: Leave out the filetypes this selection reads too.
    """
    counts: Counter[str] = Counter()
    size = 0.0
    for group, info in inventory.items():
        held: dict[str, int] = info.get("extensions") or {group: info["count"]}
        chosen = {
            filetype: files
            for filetype, files in held.items()
            if selection.reads(filetype, group=group)
            and not (unless_read_by and unless_read_by.reads(filetype, group=group))
        }
        if with_text is not None and group not in TEXT_NATIVE_GROUPS:
            chosen = {filetype: with_text[filetype].files for filetype in chosen if filetype in with_text}
        counts.update(chosen)
        size += info["size_bytes"] * sum(chosen.values()) / max(sum(held.values()), 1)
    return counts, round(size)


def estimate_workload(
    *,
    enrichment_type: EnrichmentType,
    inventory: dict[str, Any],
    params: dict[str, Any] | None = None,
    text_sizes: dict[str, TextSize] | None = None,
    ocr_pages: OcrPages | None = None,
    candidates: CandidateCounts | None = None,
    assumptions: EstimateAssumptions | None = None,
    expected: Mapping[str, Any] | None = None,
    read_before: FiletypeSelection | None = None,
) -> EnrichmentWorkload:
    """Map a `get_dataset_inventory` dict to the eligible unit count for one enrichment.

    Args:
        enrichment_type: The analytic.
        inventory: The dataset's files per filetype group, with the `expected` ones.
        params: The step's options (its defaults when omitted); they decide which files it reads.
        text_sizes: Text extracted so far, per filetype.
        ocr_pages: What OCR has to read.
        candidates: How many files look like what OCR, identity documents and emblems read.
        assumptions: What to take for the shares not counted yet; without, the most it can be is given.
        expected: The files in `inventory` that are still to be saved (`files_to_come`).
        read_before: The files its earlier runs were set to read, if it has any.
    """
    unit = work_unit(enrichment_type, params)
    options = _options(enrichment_type, params)
    candidates = candidates or CandidateCounts()
    selection = files_to_read(enrichment_type, params)
    if source := FINDING_SOURCES.get(enrichment_type):
        return EnrichmentWorkload(
            enrichment_type=enrichment_type,
            unit=unit,
            estimable=False,
            note=f"scales with {_FINDING_WORDS[source]} found",
            has_files=_count_files(inventory, selection)[0].total() > 0,
        )
    if ocr_pages is not None and not ocr_pages.are_images_chosen:
        reads_all = isinstance(options, OcrParams) and options.all_images
        ocr_pages = _choose_images(ocr_pages, candidates, assumptions=assumptions, reads_all=reads_all)
    if isinstance(options, OcrParams) and ocr_pages is not None:
        return _ocr_workload(ocr_pages, options)

    text_sizes = text_sizes or {}
    with_text = text_sizes if enrichment_type in _NEEDS_TEXT else None
    counts, byte_count = _count_files(inventory, selection, with_text=with_text)
    pages_left, images_left = 0, 0
    to_come = {
        group: held for group, held in (expected or {}).items() if with_text is None or group in TEXT_NATIVE_GROUPS
    }
    expected_units = _count_files(to_come, selection)[0].total()
    if with_text is not None and ocr_pages is not None and not ocr_pages.is_over:
        pages_left, images_left = _left_to_ocr(ocr_pages, inventory, selection)
    unit_count = counts.total() + images_left
    workload = EnrichmentWorkload(
        enrichment_type=enrichment_type,
        unit=unit,
        unit_count=unit_count,
        certain_units=counts.total() if images_left else None,
        byte_count=byte_count,
        has_files=unit_count > 0,
        expected_units=expected_units,
    )
    if read_before is not None:
        new, _ = _count_files(inventory, selection, with_text=with_text, unless_read_by=read_before)
        new_to_come, _ = _count_files(to_come, selection, unless_read_by=read_before)
        workload.new_units = new.total() - new_to_come.total() + images_left
    if enrichment_type in CANDIDATE_STEPS:
        workload.certain_units = 0
    if unit_count and enrichment_type is EnrichmentType.IDENTITY_DOCUMENT:
        share = assumptions.identity_documents if assumptions else None
        _count_candidates(
            workload, candidates.identity_documents, share, files="images and PDFs", a="identity document"
        )
    if unit_count and enrichment_type is EnrichmentType.EMBLEM_DETECTION:
        share = assumptions.images_with_emblem if assumptions else None
        _count_candidates(workload, candidates.emblems, share, files="images", a="emblem")
    if enrichment_type not in TEXT_SIZED_STEPS:
        return workload

    workload.text_bytes = _text_bytes(counts, text_sizes)
    if pages_left and workload.text_bytes is not None:
        workload.max_text_bytes = workload.text_bytes + pages_left * BYTES_PER_PAGE
    if isinstance(options, TextEmbeddingParams) and options.max_pages:
        cap = unit_count * options.max_pages * BYTES_PER_PAGE
        workload.byte_count = min(workload.byte_count, cap)
        workload.text_bytes = None if workload.text_bytes is None else min(workload.text_bytes, cap)
        workload.max_text_bytes = None if workload.max_text_bytes is None else min(workload.max_text_bytes, cap)
    return workload


def _choose_images(
    pages: OcrPages, candidates: CandidateCounts, *, assumptions: EstimateAssumptions | None, reads_all: bool
) -> OcrPages:
    """`pages` with only the images that show text: counted, assumed, or, without either, all of them."""
    if reads_all:
        return pages.model_copy(update={"are_images_chosen": True})
    share = assumptions.images_with_text if assumptions else 0.0
    if candidates.images_with_text is not None:
        assumed = math.ceil(pages.expected_images * share)
        images = candidates.images_with_text + assumed
    elif assumptions:
        images = assumed = math.ceil(pages.images * share)
    else:
        return pages
    return pages.model_copy(update={"images": images, "expected_images": assumed, "are_images_chosen": True})


def _count_candidates(
    workload: EnrichmentWorkload, count: int | None, share: float | None, *, files: str, a: str
) -> None:
    """Fill in how many files a step will read that reads only those looking like `a` (an "emblem")."""
    if count is not None:
        workload.expected_units = math.ceil(workload.expected_units * (share or 0.0))
        workload.unit_count, workload.certain_units = count + workload.expected_units, None
        workload.note = f"{workload.unit_count:,} {files} look like an {a}"
        return
    workload.is_counted = False
    workload.note = f"depends on how many of {workload.unit_count:,} {files} look like an {a}"
    if share is not None:
        workload.assumed_units = math.ceil(workload.unit_count * share)
        workload.expected_units = math.ceil(workload.expected_units * share)
        workload.note = f"if {workload.assumed_units:,} of {workload.unit_count:,} {files} look like an {a}"


def findings_workload(
    workload: EnrichmentWorkload,
    *,
    found: int,
    source: EnrichmentEstimate,
    assumptions: EstimateAssumptions | None,
) -> EnrichmentWorkload:
    """For a `FINDING_SOURCES` step: what is found by now, plus what `source` is assumed to find in what it has left.

    Args:
        workload: What `estimate_workload` gives for it.
        found: Faces or emblems nobody is assigned to yet.
        source: The estimate of the step that finds them.
        assumptions: How many it finds; without, this can only be counted once that step is over.
    """
    reads = source.eligible
    images_left = (reads.unit_count if reads.assumed_units is None else reads.assumed_units) * (1 - source.progress)
    if images_left and assumptions is None:
        return workload
    each = 0.0
    if assumptions:
        is_faces = source.enrichment_type is EnrichmentType.FACE_DETECTION
        each = assumptions.images_with_faces * assumptions.faces_per_image if is_faces else _EMBLEMS_PER_IMAGE
    to_come = math.ceil(images_left * each)
    what = _FINDING_WORDS[source.enrichment_type]
    return workload.model_copy(
        update={
            "estimable": True,
            "unit_count": found + to_come,
            "expected_units": to_come,
            "note": f"about {found + to_come:,} {what}" if to_come else f"{found:,} {what}",
        }
    )


def _ocr_workload(pages: OcrPages, options: OcrParams) -> EnrichmentWorkload:
    """OCR's pages: scans are counted; the pages of unread PDFs and images yet to be looked at are upper bounds."""
    if options.force:
        pages = pages.model_copy(update={"scanned": max(pages.pages, pages.scanned), "unread_pages": 0})
    workload = EnrichmentWorkload(
        enrichment_type=EnrichmentType.OCR,
        unit=WorkUnit.PAGE,
        unit_count=pages.total + pages.uncounted_pdfs,
        expected_units=pages.expected_images,
    )
    workload.has_files = workload.unit_count > 0
    if pages.uncounted_pdfs:
        workload.is_counted = False
        workload.note = f"scanned pages in {pages.uncounted_pdfs:,} PDFs are counted by text extraction"
        return workload
    if pages.unread_pages or (pages.images and not pages.are_images_chosen):
        workload.certain_units = pages.scanned + (pages.images if pages.are_images_chosen else 0)
    pdf_pages = pages.scanned + pages.unread_pages
    kind = "PDF" if options.force or pages.unread_pages else "scanned"
    scans = f"{pdf_pages:,} {kind} {'page' if pdf_pages == 1 else 'pages'}"
    if pages.unread_pages:
        scans = f"up to {scans}, less those text extraction can read"
    images = f"{pages.images:,} images"
    if not pages.are_images_chosen:
        images = f"up to {images} if they contain text"
    elif pages.expected_images:
        images = f"about {images} that show text"
    workload.note = ", plus ".join([scans] * (pdf_pages > 0 or not pages.images) + [images] * (pages.images > 0))
    return workload


def _left_to_ocr(pages: OcrPages, inventory: Mapping[str, Any], selection: FiletypeSelection) -> tuple[int, int]:
    """The pages OCR may still add text to in the selected files, and how many of them are images, at the most."""
    all_images, _ = _count_files({group: held for group, held in inventory.items() if group == "image"}, selection)
    images = min(pages.images, all_images.total())
    scanned = pages.scanned if selection.reads("pdf", group="document") else 0
    left = max(scanned + images - pages.read, 0)
    return left, min(left, images)


def _text_bytes(counts: Counter[str], sizes: Mapping[str, TextSize]) -> int | None:
    """The text in these files, from the ones already extracted, taking the rest to be like them."""
    if not counts:
        return 0
    known = [sizes[filetype] for filetype in counts if filetype in sizes]
    files = sum(size.files for size in known)
    return round(sum(size.bytes for size in known) / files * counts.total()) if files else None


def candidate_workload(workload: EnrichmentWorkload, *, queued: int) -> EnrichmentWorkload:
    """For a CANDIDATE_STEP that has queued its candidates, the queued count instead of the file-group upper bound.

    Not while there are files it hasn't looked for candidates in (`new_units`).
    """
    if workload.enrichment_type not in CANDIDATE_STEPS or not queued or not workload.unit_count or workload.new_units:
        return workload
    share = min(queued / workload.unit_count, 1.0)
    return workload.model_copy(
        update={
            "unit_count": queued,
            "certain_units": None,
            "is_counted": True,
            "assumed_units": None,
            "expected_units": 0,
            "byte_count": round(workload.byte_count * share),
            "note": f"{queued:,} candidates queued of {workload.unit_count:,} files",
        }
    )


def resolve_rate(
    *,
    enrichment_type: EnrichmentType,
    device: RunDevice,
    measured: dict[tuple[EnrichmentType, RunDevice], RateStat] | None = None,
    params: dict[str, Any] | None = None,
) -> ResolvedRate | None:
    """The measured rate for this analytic on this device; None until it has run here.

    Args:
        enrichment_type: The analytic.
        device: What it runs on.
        measured: `get_rates` for the same `params`.
        params: The step's options. Fewer model calls at once than usual take longer; more aren't faster, since the
            runs measured already kept the model busy.
    """
    stat = (measured or {}).get((enrichment_type, device))
    if stat is None or stat.sample_size < MIN_SAMPLES_FOR_MEASURED:
        return None
    rate = ResolvedRate(
        enrichment_type=enrichment_type,
        device=device,
        unit=work_unit(enrichment_type, params),
        seconds_per_unit=stat.seconds_per_unit,
        low_per_unit=stat.low_per_unit,
        high_per_unit=stat.high_per_unit,
        seconds_per_text_byte=stat.seconds_per_text_byte,
        startup_seconds=stat.startup_seconds,
        is_this_computer=stat.is_this_computer,
        sample_size=stat.sample_size,
    )

    chosen = getattr(_options(enrichment_type, params), "concurrency", None)
    usual = getattr(_options(enrichment_type, None), "concurrency", None)
    if rate.unit == WorkUnit.LLM_FILE and chosen and usual and chosen < usual:
        factor = usual / chosen
        rate.seconds_per_unit *= factor
        rate.low_per_unit *= factor
        rate.high_per_unit *= factor

    return rate


def estimate_enrichment(
    *,
    workload: EnrichmentWorkload,
    rate: ResolvedRate | None,
    progress: float = 0.0,
) -> EnrichmentEstimate:
    """Combine an eligible workload and a measured rate into the remaining wall time (the undone share).

    `estimate_seconds` and `high_seconds` assume everything that may need processing does; `low_seconds` only
    what is sure to. Work that can't be counted yet has no time, unless `EstimateAssumptions` say how much there is.
    """
    prerequisites = enrichment_prerequisites(workload.enrichment_type)

    def _bare(basis: str) -> EnrichmentEstimate:
        return EnrichmentEstimate(
            enrichment_type=workload.enrichment_type,
            device=rate.device if rate else RunDevice.NA,
            eligible=workload,
            prerequisites=prerequisites,
            progress=round(progress, 4),
            startup_seconds=rate.startup_seconds if rate else None,
            confidence=EstimateConfidence.NONE,
            is_this_computer=rate is None or rate.is_this_computer,
            basis=basis,
        )

    if not workload.estimable:
        return _bare(workload.note or "not estimable from the file inventory")
    if workload.unit_count == 0:
        return _bare((workload.has_files and workload.note) or "no eligible files in this dataset")
    if not workload.is_counted and workload.assumed_units is None:
        return _bare(workload.note or "not counted yet")
    if rate is None:
        return _bare("no run history yet")

    left = 1.0 - min(max(progress, 0.0), 1.0)
    most = workload.unit_count if workload.assumed_units is None else workload.assumed_units
    least = most if workload.certain_units is None or workload.assumed_units is not None else workload.certain_units
    seconds, least_seconds = most * rate.seconds_per_unit, least * rate.seconds_per_unit
    if workload.text_bytes is not None and rate.seconds_per_text_byte is not None:
        most_text = workload.text_bytes if workload.max_text_bytes is None else workload.max_text_bytes
        seconds, least_seconds = (size * rate.seconds_per_text_byte for size in (most_text, workload.text_bytes))
    startup = rate.startup_seconds if left else 0.0
    low, high = (
        work * left * bound / (rate.seconds_per_unit or 1)
        for work, bound in ((least_seconds, rate.low_per_unit), (seconds, rate.high_per_unit))
    )
    runs = "run" if rate.sample_size == 1 else "runs"
    where = "" if rate.is_this_computer else ", none on this computer"

    return EnrichmentEstimate(
        enrichment_type=workload.enrichment_type,
        device=rate.device,
        eligible=workload,
        prerequisites=prerequisites,
        progress=round(progress, 4),
        estimate_seconds=round(startup + seconds * left, 1),
        low_seconds=round(startup + low, 1),
        high_seconds=round(startup + high, 1),
        startup_seconds=round(startup, 1),
        confidence=EstimateConfidence.MEASURED,
        is_this_computer=rate.is_this_computer,
        basis=f"median of {rate.sample_size} prior {rate.device.value} {runs}{where}",
    )


def at_pace(estimate: EnrichmentEstimate, *, seconds_left: float) -> EnrichmentEstimate:
    """The same analytic while it runs: how fast it is going says more than how fast earlier runs went."""
    seconds = round(seconds_left, 1)
    return estimate.model_copy(
        update={
            "estimate_seconds": seconds,
            "low_seconds": seconds,
            "high_seconds": seconds,
            "startup_seconds": 0.0,
            "confidence": EstimateConfidence.MEASURED,
            "is_this_computer": True,
            "basis": "the pace of this run",
        }
    )


def total_estimate_seconds(estimates: Iterable[EnrichmentEstimate]) -> float:
    """Sequential-run total: analytics run one after another, so estimates add up."""
    return round(sum(e.estimate_seconds or 0.0 for e in estimates), 1)


def format_duration(seconds: float | None) -> str:
    """Compact human string: `~45s`, `~12 min`, `~2.5 h`, `~1.4 d`."""
    if seconds is None:
        return "n/a"
    if seconds < 90:
        return f"~{round(seconds)}s"
    minutes = seconds / 60
    if minutes < 90:
        return f"~{round(minutes)} min"
    hours = minutes / 60
    if hours < 36:
        return f"~{hours:.1f} h"
    return f"~{hours / 24:.1f} d"
