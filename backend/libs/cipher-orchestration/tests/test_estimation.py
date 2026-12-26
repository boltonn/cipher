"""Pure-logic tests for enrichment time estimation (no DB)."""

from cipher.schemas.ingestion.enrichment import EnrichmentType
from cipher.schemas.ingestion.estimation import (
    BYTES_PER_PAGE,
    MIN_SAMPLES_FOR_MEASURED,
    EstimateConfidence,
    OcrPages,
    RateStat,
    RunDevice,
    TextSize,
    estimate_enrichment,
    estimate_workload,
    format_duration,
    resolve_rate,
    total_estimate_seconds,
)

INVENTORY = {
    "image": {"count": 1000, "size_bytes": 800_000_000},
    "document": {"count": 200, "size_bytes": 300_000_000},
    "email": {"count": 4000, "size_bytes": 120_000_000},
    "contact": {"count": 30, "size_bytes": 50_000},
    "archive": {"count": 5, "size_bytes": 10_000},
}


def test_workload_maps_groups_to_eligible_units():
    image = estimate_workload(enrichment_type=EnrichmentType.IMAGE_EMBEDDING, inventory=INVENTORY)
    assert image.unit_count == 1000

    text = estimate_workload(enrichment_type=EnrichmentType.TEXT_EXTRACTION, inventory=INVENTORY)
    assert text.unit_count == 4200  # document + email, never archive/image

    contact = estimate_workload(enrichment_type=EnrichmentType.CONTACT_EXTRACTION, inventory=INVENTORY)
    assert contact.unit_count == 30


def test_workload_not_estimable_for_face_matching():
    w = estimate_workload(enrichment_type=EnrichmentType.FACE_MATCHING, inventory=INVENTORY)
    assert w.estimable is False and w.unit_count == 0


def test_max_pages_caps_byte_count():
    capped = estimate_workload(
        enrichment_type=EnrichmentType.TEXT_EXTRACTION, inventory=INVENTORY, params={"maxPages": 2}
    )
    assert (
        capped.byte_count
        < estimate_workload(enrichment_type=EnrichmentType.TEXT_EXTRACTION, inventory=INVENTORY).byte_count
    )


def _measured(enrichment_type: EnrichmentType, device: RunDevice, seconds_per_unit: float = 0.2) -> dict:
    stat = RateStat(
        enrichment_type=enrichment_type,
        device=device,
        seconds_per_unit=seconds_per_unit,
        low_per_unit=seconds_per_unit / 2,
        high_per_unit=seconds_per_unit * 2,
        sample_size=MIN_SAMPLES_FOR_MEASURED,
    )
    return {(enrichment_type, device): stat}


def test_resolve_rate_is_measured_only():
    assert resolve_rate(enrichment_type=EnrichmentType.IMAGE_EMBEDDING, device=RunDevice.CPU, measured={}) is None
    measured = _measured(EnrichmentType.IMAGE_EMBEDDING, RunDevice.CPU)
    resolved = resolve_rate(enrichment_type=EnrichmentType.IMAGE_EMBEDDING, device=RunDevice.CPU, measured=measured)
    assert resolved is not None and resolved.seconds_per_unit == 0.2
    # a rate measured on another device doesn't count
    assert (
        resolve_rate(enrichment_type=EnrichmentType.IMAGE_EMBEDDING, device=RunDevice.CUDA, measured=measured) is None
    )


def test_resolve_rate_concurrency_speeds_up_llm_only():
    llm = _measured(EnrichmentType.EVENT_EXTRACTION, RunDevice.NA, 3.0)
    base = resolve_rate(enrichment_type=EnrichmentType.EVENT_EXTRACTION, device=RunDevice.NA, measured=llm)
    fast = resolve_rate(
        enrichment_type=EnrichmentType.EVENT_EXTRACTION, device=RunDevice.NA, measured=llm, params={"concurrency": 4}
    )
    assert fast is not None and base is not None
    assert fast.seconds_per_unit < base.seconds_per_unit

    img = _measured(EnrichmentType.IMAGE_EMBEDDING, RunDevice.CPU)
    img_base = resolve_rate(enrichment_type=EnrichmentType.IMAGE_EMBEDDING, device=RunDevice.CPU, measured=img)
    img_conc = resolve_rate(
        enrichment_type=EnrichmentType.IMAGE_EMBEDDING, device=RunDevice.CPU, measured=img, params={"concurrency": 4}
    )
    assert img_base is not None and img_conc is not None
    assert img_base.seconds_per_unit == img_conc.seconds_per_unit


def test_estimate_enrichment_states():
    workload = estimate_workload(enrichment_type=EnrichmentType.IMAGE_EMBEDDING, inventory=INVENTORY)
    unknown = estimate_enrichment(workload=workload, rate=None)
    assert unknown.confidence is EstimateConfidence.NONE and unknown.estimate_seconds is None

    rate = resolve_rate(
        enrichment_type=EnrichmentType.IMAGE_EMBEDDING,
        device=RunDevice.CPU,
        measured=_measured(EnrichmentType.IMAGE_EMBEDDING, RunDevice.CPU),
    )
    full = estimate_enrichment(workload=workload, rate=rate)
    assert full.confidence is EstimateConfidence.MEASURED
    assert full.low_seconds is not None and full.estimate_seconds is not None and full.high_seconds is not None
    assert full.low_seconds <= full.estimate_seconds <= full.high_seconds
    assert full.estimate_seconds == 1000 * 0.2

    half = estimate_enrichment(workload=workload, rate=rate, progress=0.5)
    assert half.estimate_seconds == full.estimate_seconds / 2  # only the undone share remains


def test_prerequisites_surface_on_estimate():
    est = estimate_enrichment(
        workload=estimate_workload(enrichment_type=EnrichmentType.TEXT_EMBEDDING, inventory=INVENTORY),
        rate=None,
    )
    assert EnrichmentType.TEXT_EXTRACTION in est.prerequisites


def test_total_is_sequential_sum():
    a = estimate_enrichment(
        workload=estimate_workload(enrichment_type=EnrichmentType.IMAGE_EMBEDDING, inventory=INVENTORY),
        rate=resolve_rate(
            enrichment_type=EnrichmentType.IMAGE_EMBEDDING,
            device=RunDevice.CPU,
            measured=_measured(EnrichmentType.IMAGE_EMBEDDING, RunDevice.CPU),
        ),
    )
    b = estimate_enrichment(
        workload=estimate_workload(enrichment_type=EnrichmentType.FACE_MATCHING, inventory=INVENTORY),
        rate=None,
    )
    assert total_estimate_seconds([a, b]) == a.estimate_seconds  # b contributes nothing


def test_format_duration_scales():
    assert format_duration(None) == "n/a"
    assert format_duration(30).endswith("s")
    assert "min" in format_duration(600)
    assert format_duration(7200).endswith("h")
    assert format_duration(400_000).endswith("d")


def test_a_candidate_step_is_estimated_from_what_it_queued_not_every_file():
    """2,068 images + documents but 156 candidates queued: 156 LLM files, bytes scaled to match."""
    from cipher.schemas.ingestion.estimation import candidate_workload

    inventory = {"image": {"count": 1404, "size_bytes": 1404_000}, "document": {"count": 664, "size_bytes": 664_000}}
    upper = estimate_workload(enrichment_type=EnrichmentType.IDENTITY_DOCUMENT, inventory=inventory)
    assert upper.unit_count == 2068
    queued = candidate_workload(upper, queued=156)
    assert (queued.unit_count, queued.byte_count) == (156, 156_000)
    assert candidate_workload(upper, queued=0) is upper
    embedding = estimate_workload(enrichment_type=EnrichmentType.IMAGE_EMBEDDING, inventory=inventory)
    assert candidate_workload(embedding, queued=10) is embedding


def test_steps_that_read_text_are_timed_by_its_size():
    sizes = {"document": TextSize(files=10, bytes=1_000_000)}
    inventory = {"document": {"count": 100, "size_bytes": 1}}
    workload = estimate_workload(
        enrichment_type=EnrichmentType.SELECTOR_EXTRACTION, inventory=inventory, text_sizes=sizes
    )
    assert workload.text_bytes == 10_000_000  # the 90 files without text yet taken to be like the 10 with it
    stat = _measured(EnrichmentType.SELECTOR_EXTRACTION, RunDevice.NA)[
        (EnrichmentType.SELECTOR_EXTRACTION, RunDevice.NA)
    ].model_copy(update={"seconds_per_text_byte": 1e-5})
    rate = resolve_rate(
        enrichment_type=EnrichmentType.SELECTOR_EXTRACTION,
        device=RunDevice.NA,
        measured={(EnrichmentType.SELECTOR_EXTRACTION, RunDevice.NA): stat},
    )
    estimate = estimate_enrichment(workload=workload, rate=rate)
    assert (estimate.low_seconds, estimate.estimate_seconds, estimate.high_seconds) == (50, 100, 200)

    images = estimate_workload(enrichment_type=EnrichmentType.IMAGE_EMBEDDING, inventory=INVENTORY, text_sizes=sizes)
    assert images.text_bytes is None


def test_startup_is_added_once_and_only_while_work_is_left():
    stat = _measured(EnrichmentType.IMAGE_EMBEDDING, RunDevice.CPU)[
        (EnrichmentType.IMAGE_EMBEDDING, RunDevice.CPU)
    ].model_copy(update={"startup_seconds": 30.0, "is_this_computer": False})
    rate = resolve_rate(
        enrichment_type=EnrichmentType.IMAGE_EMBEDDING,
        device=RunDevice.CPU,
        measured={(EnrichmentType.IMAGE_EMBEDDING, RunDevice.CPU): stat},
    )
    workload = estimate_workload(enrichment_type=EnrichmentType.IMAGE_EMBEDDING, inventory=INVENTORY)
    half = estimate_enrichment(workload=workload, rate=rate, progress=0.5)
    assert half.estimate_seconds == 30 + 100
    assert "none on this computer" in half.basis
    assert estimate_enrichment(workload=workload, rate=rate, progress=1.0).estimate_seconds == 0


def _ocr(pages: OcrPages, seconds_per_page: float = 1.0):
    stat = _measured(EnrichmentType.OCR, RunDevice.CPU, seconds_per_page)[(EnrichmentType.OCR, RunDevice.CPU)]
    stat = stat.model_copy(update={"low_per_unit": seconds_per_page, "high_per_unit": seconds_per_page})
    rate = resolve_rate(
        enrichment_type=EnrichmentType.OCR,
        device=RunDevice.CPU,
        measured={(EnrichmentType.OCR, RunDevice.CPU): stat},
    )
    workload = estimate_workload(enrichment_type=EnrichmentType.OCR, inventory=INVENTORY, ocr_pages=pages)
    return estimate_enrichment(workload=workload, rate=rate)


def test_ocr_is_timed_by_scanned_pages_not_files():
    """100 PDFs that are all scans, 200 pages each: every page counts, at both ends."""
    estimate = _ocr(OcrPages(scanned=20_000))
    assert (estimate.low_seconds, estimate.high_seconds) == (20_000, 20_000)


def test_ocr_high_end_reads_every_image_until_it_has_chosen():
    before = _ocr(OcrPages(scanned=24, images=72))
    assert (before.low_seconds, before.high_seconds) == (24, 96)
    chosen = _ocr(OcrPages(scanned=24, images=5, is_queued=True))
    assert (chosen.low_seconds, chosen.high_seconds) == (29, 29)


def test_ocr_has_no_time_before_scans_are_counted():
    estimate = _ocr(OcrPages(images=3, unread_pdfs=100))
    assert estimate.estimate_seconds is None
    assert "100 PDFs" in estimate.basis


def test_text_steps_allow_for_the_text_ocr_will_add():
    def workload(pages: OcrPages):
        return estimate_workload(
            enrichment_type=EnrichmentType.SELECTOR_EXTRACTION,
            inventory={"document": {"count": 1, "size_bytes": 1}},
            text_sizes={"document": TextSize(files=1, bytes=1_000)},
            ocr_pages=pages,
        )

    left = workload(OcrPages(scanned=10, read=4))
    assert (left.text_bytes, left.max_text_bytes) == (1_000, 1_000 + 6 * BYTES_PER_PAGE)
    assert workload(OcrPages(scanned=10, is_queued=True, is_over=True)).max_text_bytes is None
