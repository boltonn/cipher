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

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from pydantic import Field

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas.ingestion.enrichment import EnrichmentType, enrichment_prerequisites


class WorkUnit(StrEnum):
    """The thing an enrichment's runtime scales linearly with."""

    IMAGE = "image"
    FACE = "face"
    LLM_FILE = "llm_file"
    TABLE_ROW = "table_row"
    FILE = "file"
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
GPU_ONLY: frozenset[EnrichmentType] = frozenset({EnrichmentType.OCR})


def run_device(
    enrichment_type: EnrichmentType, accelerator: RunDevice = RunDevice.CUDA, params: dict | None = None
) -> RunDevice:
    """The device class an analytic actually runs on, matching what `record_run` stores.

    Args:
        enrichment_type: The analytic.
        accelerator: Device used by analytics that accept `--device`.
        params: The step's request parameters; OCR with `engine: indra` runs on CPU.

    Returns:
        `accelerator` for device-selectable analytics, CUDA for GPU-only ones, else NA.
    """
    if enrichment_type in DEVICE_SELECTABLE:
        return accelerator
    if enrichment_type == EnrichmentType.OCR and (params or {}).get("engine") == "indra":
        return RunDevice.CPU
    if enrichment_type in GPU_ONLY:
        return RunDevice.CUDA
    return RunDevice.NA


class EstimateConfidence(StrEnum):
    MEASURED = "measured"
    NONE = "none"


# `filetype_group` values (from the filetyper) whose files carry extractable
# text. The document/email workflows filter on exactly these.
TEXT_GROUPS: tuple[str, ...] = ("document", "email")

# ~bytes of extractable content per page -- used to apply a `maxPages` cap as a
# proportional byte cut. Matches the `benchmark-storage` note that ~35k chars
# approximates a 10-page OCR'd PDF.
BYTES_PER_PAGE = 3_500

MIN_SAMPLES_FOR_MEASURED = 1

# Surfaced in the request wizard, roughly in pipeline order.
ESTIMATE_ORDER: tuple[EnrichmentType, ...] = (
    EnrichmentType.ARCHIVE_EXTRACTION,
    EnrichmentType.TEXT_EXTRACTION,
    EnrichmentType.IMAGE_EXTRACTION,
    EnrichmentType.OCR,
    EnrichmentType.TEXT_EMBEDDING,
    EnrichmentType.IMAGE_EMBEDDING,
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

CANDIDATE_STEPS = frozenset(
    {
        EnrichmentType.ARCHIVE_EXTRACTION,
        EnrichmentType.IMAGE_EXTRACTION,
        EnrichmentType.IDENTITY_DOCUMENT,
        EnrichmentType.OCR,
    }
)
"""Steps whose file groups are an upper bound: they queue only real candidates, so once queued that count is the work."""

_ELIGIBLE_GROUPS: dict[EnrichmentType, tuple[str, ...]] = {
    # Upper bound: the group also holds non-containers (onnx, npy, ...) the analytic leaves alone.
    EnrichmentType.ARCHIVE_EXTRACTION: ("archive",),
    # Upper bound: PDF and Office files only (spreadsheets are in `table`).
    EnrichmentType.IMAGE_EXTRACTION: ("document", "table"),
    EnrichmentType.IMAGE_EMBEDDING: ("image",),
    EnrichmentType.EXIF_LOCATION: ("image",),
    EnrichmentType.FACE_DETECTION: ("image",),
    EnrichmentType.PLATE_DETECTION: ("image",),
    EnrichmentType.EMBLEM_DETECTION: ("image",),
    # Upper bound: only candidates (an MRZ, document words or a CLIP score) are read.
    EnrichmentType.IDENTITY_DOCUMENT: ("image", "document"),
    EnrichmentType.TEXT_EXTRACTION: TEXT_GROUPS,
    # Upper bound: only image-based PDF pages + (optionally CLIP-filtered) images are OCR'd.
    EnrichmentType.OCR: ("document", "image"),
    EnrichmentType.TEXT_EMBEDDING: TEXT_GROUPS,
    EnrichmentType.SELECTOR_EXTRACTION: TEXT_GROUPS,
    EnrichmentType.ENTITY_EXTRACTION: TEXT_GROUPS,
    EnrichmentType.RELATIONSHIP_EXTRACTION: TEXT_GROUPS,
    EnrichmentType.EVENT_EXTRACTION: TEXT_GROUPS,
    EnrichmentType.CONTACT_EXTRACTION: ("contact",),
    EnrichmentType.SIGNATURE_EXTRACTION: ("email",),
    EnrichmentType.TEXT_SUMMARIZATION: ("document", "email", "table"),
    EnrichmentType.LANGUAGE_DETECTION: TEXT_GROUPS,
    EnrichmentType.TRANSLATION: TEXT_GROUPS,
}

# Anything not listed counts files (`WorkUnit.FILE`).
_UNIT: dict[EnrichmentType, WorkUnit] = {
    EnrichmentType.IMAGE_EMBEDDING: WorkUnit.IMAGE,
    EnrichmentType.EXIF_LOCATION: WorkUnit.IMAGE,
    EnrichmentType.FACE_DETECTION: WorkUnit.IMAGE,
    EnrichmentType.PLATE_DETECTION: WorkUnit.IMAGE,
    EnrichmentType.EMBLEM_DETECTION: WorkUnit.IMAGE,
    EnrichmentType.IDENTITY_DOCUMENT: WorkUnit.LLM_FILE,
    EnrichmentType.FACE_MATCHING: WorkUnit.FACE,
    EnrichmentType.FACE_CLUSTERING: WorkUnit.FACE,
    EnrichmentType.EVENT_EXTRACTION: WorkUnit.LLM_FILE,
    EnrichmentType.SIGNATURE_EXTRACTION: WorkUnit.LLM_FILE,
    EnrichmentType.TABLE_EXTRACTION: WorkUnit.TABLE_ROW,
    EnrichmentType.TEXT_SUMMARIZATION: WorkUnit.LLM_FILE,
    EnrichmentType.TRANSLATION: WorkUnit.LLM_FILE,
}


class EnrichmentWorkload(BaseModel):
    """The eligible slice of a dataset an enrichment would process."""

    enrichment_type: EnrichmentType
    unit: WorkUnit
    unit_count: int = 0
    byte_count: int = 0
    estimable: bool = True
    note: str | None = None


class RateStat(BaseModel):
    """Measured seconds-per-unit percentiles for one (enrichment, device)."""

    enrichment_type: EnrichmentType
    device: RunDevice
    seconds_per_unit: float
    low_per_unit: float
    high_per_unit: float
    sample_size: int


class ResolvedRate(BaseModel):
    """The throughput an estimate is actually computed from."""

    enrichment_type: EnrichmentType
    device: RunDevice
    unit: WorkUnit
    seconds_per_unit: float
    low_per_unit: float
    high_per_unit: float
    sample_size: int


class EnrichmentEstimate(BaseModel):
    """A rough wall-time estimate for one enrichment over one dataset."""

    enrichment_type: EnrichmentType
    device: RunDevice = RunDevice.NA
    eligible: EnrichmentWorkload
    estimate_seconds: float | None = None
    low_seconds: float | None = None
    high_seconds: float | None = None
    confidence: EstimateConfidence = EstimateConfidence.NONE
    basis: str
    prerequisites: list[EnrichmentType] = Field(default_factory=list)
    progress: float = 0.0


class DatasetEnrichmentEstimates(BaseModel):
    """Per-enrichment estimates for one dataset, each on the device it runs on."""

    dataset_id: str = Field(description="Dataset this belongs to")
    is_staged: bool
    accelerator: RunDevice
    date_generated: datetime
    items: list[EnrichmentEstimate]


def work_unit(enrichment_type: EnrichmentType) -> WorkUnit:
    """What an analytic's measured rate is per (runs recorded in another unit aren't comparable)."""
    return _UNIT.get(enrichment_type, WorkUnit.FILE)


def estimate_workload(
    *,
    enrichment_type: EnrichmentType,
    inventory: dict[str, Any],
    params: dict[str, Any] | None = None,
) -> EnrichmentWorkload:
    """Map a `get_dataset_inventory` dict to the eligible unit count for one enrichment."""
    unit = _UNIT.get(enrichment_type, WorkUnit.FILE)
    groups = _ELIGIBLE_GROUPS.get(enrichment_type)
    if groups is None:
        if enrichment_type in (EnrichmentType.FACE_MATCHING, EnrichmentType.FACE_CLUSTERING):
            note = "scales with detected faces"
        elif enrichment_type is EnrichmentType.EMBLEM_MATCHING:
            note = "scales with found emblems"
        elif enrichment_type is EnrichmentType.TABLE_EXTRACTION:
            note = "scales with mapped table rows"
        else:
            note = "scales with message count, not the file inventory"
        return EnrichmentWorkload(enrichment_type=enrichment_type, unit=unit, estimable=False, note=note)

    params = params or {}
    if chosen := params.get("filetypeGroups") or params.get("filetype_groups"):
        groups = tuple(chosen)
    unit_count = 0
    byte_count = 0
    for group in groups:
        info = inventory.get(group)
        if not info:
            continue
        unit_count += int(info.get("count", 0))
        byte_count += int(info.get("size_bytes", 0))

    max_pages = params.get("maxPages") or params.get("max_pages")
    if max_pages and unit_count:
        byte_count = min(byte_count, unit_count * int(max_pages) * BYTES_PER_PAGE)

    return EnrichmentWorkload(enrichment_type=enrichment_type, unit=unit, unit_count=unit_count, byte_count=byte_count)


def candidate_workload(workload: EnrichmentWorkload, *, queued: int) -> EnrichmentWorkload:
    """For a CANDIDATE_STEP that has queued its candidates, the queued count instead of the file-group upper bound."""
    if workload.enrichment_type not in CANDIDATE_STEPS or not queued or not workload.unit_count:
        return workload
    share = min(queued / workload.unit_count, 1.0)
    return workload.model_copy(
        update={
            "unit_count": queued,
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
    """The measured rate for this analytic on this device; None until it has run here."""
    params = params or {}
    stat = (measured or {}).get((enrichment_type, device))
    if stat is None or stat.sample_size < MIN_SAMPLES_FOR_MEASURED:
        return None
    rate = ResolvedRate(
        enrichment_type=enrichment_type,
        device=device,
        unit=_UNIT.get(enrichment_type, WorkUnit.FILE),
        seconds_per_unit=stat.seconds_per_unit,
        low_per_unit=stat.low_per_unit,
        high_per_unit=stat.high_per_unit,
        sample_size=stat.sample_size,
    )

    concurrency = int(params.get("concurrency", 1) or 1)
    if rate.unit == WorkUnit.LLM_FILE and concurrency > 1:
        factor = 1.0 / min(concurrency, 8)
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
    """Combine an eligible workload and a measured rate into the remaining wall time (the undone share)."""
    prerequisites = enrichment_prerequisites(workload.enrichment_type)

    def _bare(basis: str) -> EnrichmentEstimate:
        return EnrichmentEstimate(
            enrichment_type=workload.enrichment_type,
            device=rate.device if rate else RunDevice.NA,
            eligible=workload,
            prerequisites=prerequisites,
            progress=round(progress, 4),
            confidence=EstimateConfidence.NONE,
            basis=basis,
        )

    if not workload.estimable:
        return _bare(workload.note or "not estimable from the file inventory")
    if workload.unit_count == 0:
        return _bare("no eligible files in this dataset")
    if rate is None:
        return _bare("no run history yet")

    remaining = workload.unit_count * (1.0 - min(max(progress, 0.0), 1.0))
    runs = "run" if rate.sample_size == 1 else "runs"

    return EnrichmentEstimate(
        enrichment_type=workload.enrichment_type,
        device=rate.device,
        eligible=workload,
        prerequisites=prerequisites,
        progress=round(progress, 4),
        estimate_seconds=round(remaining * rate.seconds_per_unit, 1),
        low_seconds=round(remaining * rate.low_per_unit, 1),
        high_seconds=round(remaining * rate.high_per_unit, 1),
        confidence=EstimateConfidence.MEASURED,
        basis=f"median of {rate.sample_size} prior {rate.device.value} {runs}",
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
