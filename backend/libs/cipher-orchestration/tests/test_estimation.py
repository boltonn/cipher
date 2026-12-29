"""Pure-logic tests for enrichment time estimation (no DB)."""

from cipher.schemas.ingestion.enrichment import EnrichmentType, FiletypeSelection, ProcessingStatus
from cipher.schemas.ingestion.estimation import (
    BYTES_PER_PAGE,
    MIN_SAMPLES_FOR_MEASURED,
    CandidateCounts,
    EnrichmentWorkload,
    EstimateAssumptions,
    EstimateConfidence,
    OcrPages,
    RateStat,
    RunDevice,
    TextSize,
    WorkUnit,
    estimate_enrichment,
    estimate_workload,
    files_to_come,
    files_to_read,
    findings_workload,
    format_duration,
    resolve_rate,
    total_estimate_seconds,
    with_expected,
    work_unit,
)

INVENTORY = {
    "image": {"count": 1000, "size_bytes": 800_000_000, "extensions": {"jpeg": 1000}},
    "document": {"count": 200, "size_bytes": 300_000_000, "extensions": {"pdf": 200}},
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
    assert w.has_files
    assert not estimate_workload(enrichment_type=EnrichmentType.TABLE_EXTRACTION, inventory=INVENTORY).has_files


def test_max_pages_caps_byte_count():
    sizes = {"pdf": TextSize(files=200, bytes=200 * 100 * BYTES_PER_PAGE)}

    def embedding(**params):
        return estimate_workload(
            enrichment_type=EnrichmentType.TEXT_EMBEDDING,
            inventory=INVENTORY,
            text_sizes=sizes,
            params={"filetypeGroups": ["document"], **params},
        )

    assert embedding().text_bytes == 200 * 100 * BYTES_PER_PAGE
    assert embedding(maxPages=2).text_bytes == 200 * 2 * BYTES_PER_PAGE
    assert embedding(maxPages=2).byte_count < embedding().byte_count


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


def test_fewer_model_calls_at_once_take_longer_but_more_are_not_faster():
    def seconds(**params) -> float:
        rate = resolve_rate(
            enrichment_type=EnrichmentType.SIGNATURE_EXTRACTION,
            device=RunDevice.NA,
            measured=_measured(EnrichmentType.SIGNATURE_EXTRACTION, RunDevice.NA, 3.0),
            params=params,
        )
        assert rate is not None
        return rate.seconds_per_unit

    assert seconds() == seconds(concurrency=16) == seconds(concurrency=64) == 3.0  # measured at the usual 16
    assert seconds(concurrency=4) == 12.0


TYPED = {
    "document": {"count": 100, "size_bytes": 1000, "extensions": {"pdf": 60, "json": 40}},
    "email": {"count": 10, "size_bytes": 100, "extensions": {"eml": 10}},
    "image": {"count": 50, "size_bytes": 500, "extensions": {"jpeg": 50}},
    "text": {"count": 7, "size_bytes": 70, "extensions": {"markdown": 5, "ini": 2}},
    "application": {"count": 4, "size_bytes": 40, "extensions": {"ics": 3, "exe": 1}},
}


def _files(enrichment_type: EnrichmentType, sizes: dict[str, TextSize] | None = None, **params) -> int:
    return estimate_workload(
        enrichment_type=enrichment_type, inventory=TYPED, params=params, text_sizes=sizes
    ).unit_count


def test_file_types_left_out_are_not_timed():
    step = EnrichmentType.SELECTOR_EXTRACTION
    assert _files(step) == 110
    assert _files(step, filetypeGroups=["document"]) == 100
    assert _files(step, filetypeGroups=["document"], excludeFiletypes=["json"]) == 60
    sizes = {"markdown": TextSize(files=5, bytes=50)}
    assert _files(step, sizes, filetypeGroups=["email"], filetypes=["markdown"]) == 15
    capped = estimate_workload(
        enrichment_type=step, inventory=TYPED, params={"filetypeGroups": ["document"], "excludeFiletypes": ["json"]}
    )
    assert capped.byte_count == 600


def test_files_chosen_after_a_run_are_new_work():
    mail = FiletypeSelection(filetype_groups=["email"])

    def selectors(**params):
        return estimate_workload(
            enrichment_type=EnrichmentType.SELECTOR_EXTRACTION, inventory=INVENTORY, params=params, read_before=mail
        )

    assert selectors().new_units == 200
    assert selectors(filetypeGroups=["email"]).new_units == 0


def test_images_count_for_text_steps_once_they_have_text_but_always_for_summaries():
    assert _files(EnrichmentType.TEXT_EMBEDDING) == 110
    assert _files(EnrichmentType.TEXT_EMBEDDING, {"jpeg": TextSize(files=8, bytes=80)}) == 118
    assert _files(EnrichmentType.TEXT_SUMMARIZATION) == 160


def test_events_are_calendar_files_until_the_model_reads_mail():
    step = EnrichmentType.EVENT_EXTRACTION
    assert (_files(step), work_unit(step)) == (3, WorkUnit.FILE)
    assert (_files(step, llm=True), work_unit(step, {"llm": True})) == (13, WorkUnit.LLM_FILE)
    assert _files(step, llm=True, docs=True) == 113


def test_ocr_options_change_what_it_is_sure_to_read():
    def ocr(**params):
        return estimate_workload(
            enrichment_type=EnrichmentType.OCR,
            inventory=TYPED,
            params=params,
            ocr_pages=OcrPages(scanned=24, pages=300, images=50),
        )

    assert (ocr().certain_units, ocr().unit_count) == (24, 74)
    assert (ocr(allImages=True).certain_units, ocr(allImages=True).unit_count) == (None, 74)
    assert (ocr(force=True).certain_units, ocr(force=True).unit_count) == (300, 350)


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
    """2,068 images + PDFs but 156 candidates queued: 156 LLM files, bytes scaled to match."""
    from cipher.schemas.ingestion.estimation import candidate_workload

    inventory = {
        "image": {"count": 1404, "size_bytes": 1404_000, "extensions": {"jpeg": 1404}},
        "document": {"count": 664, "size_bytes": 664_000, "extensions": {"pdf": 664}},
    }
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
    assert not half.is_this_computer
    assert estimate_enrichment(workload=workload, rate=rate, progress=1.0).estimate_seconds == 0


def _ocr(pages: OcrPages, seconds_per_page: float = 1.0, *, with_text: int | None = None, **params):
    stat = _measured(EnrichmentType.OCR, RunDevice.CPU, seconds_per_page)[(EnrichmentType.OCR, RunDevice.CPU)]
    stat = stat.model_copy(update={"low_per_unit": seconds_per_page, "high_per_unit": seconds_per_page})
    rate = resolve_rate(
        enrichment_type=EnrichmentType.OCR,
        device=RunDevice.CPU,
        measured={(EnrichmentType.OCR, RunDevice.CPU): stat},
    )
    workload = estimate_workload(
        enrichment_type=EnrichmentType.OCR,
        inventory=INVENTORY,
        ocr_pages=pages,
        params=params,
        candidates=CandidateCounts(images_with_text=with_text),
    )
    return estimate_enrichment(workload=workload, rate=rate)


def test_ocr_is_timed_by_scanned_pages_not_files():
    """100 PDFs that are all scans, 200 pages each: every page counts, at both ends."""
    estimate = _ocr(OcrPages(scanned=20_000))
    assert (estimate.low_seconds, estimate.high_seconds) == (20_000, 20_000)


def test_ocr_high_end_reads_every_image_until_the_ones_to_read_are_known():
    def ends(estimate):
        return estimate.low_seconds, estimate.high_seconds

    pages = OcrPages(scanned=24, images=72)
    assert ends(_ocr(pages)) == (24, 96)
    assert ends(_ocr(pages, with_text=5)) == (29, 29)
    assert ends(_ocr(pages, with_text=5, allImages=True)) == (96, 96)
    assert ends(_ocr(OcrPages(scanned=24, images=7, are_images_chosen=True), with_text=5)) == (31, 31)


def test_identity_documents_have_no_time_until_they_are_counted():
    """The most it could be isn't shown as the time: 1,200 images and PDFs may hold no identity document at all."""
    step = EnrichmentType.IDENTITY_DOCUMENT
    rate = resolve_rate(enrichment_type=step, device=RunDevice.NA, measured=_measured(step, RunDevice.NA, 4.0))

    def estimate(count: int | None, assumptions: EstimateAssumptions | None = None):
        workload = estimate_workload(
            enrichment_type=step,
            inventory=INVENTORY,
            candidates=CandidateCounts(identity_documents=count),
            assumptions=assumptions,
        )
        return estimate_enrichment(workload=workload, rate=rate)

    unknown = estimate(None)
    assert unknown.estimate_seconds is None and not unknown.eligible.is_counted
    assert total_estimate_seconds([unknown]) == 0
    assert "1,200 images and PDFs" in unknown.basis

    assumed = estimate(None, EstimateAssumptions(identity_documents=0.05))
    assert (assumed.eligible.assumed_units, assumed.estimate_seconds) == (60, 60 * 4)
    assert (assumed.low_seconds, assumed.high_seconds) == (60 * 2, 60 * 8)
    assert not assumed.eligible.is_counted  # still the user's assumption, and shown as one

    counted = estimate(12, EstimateAssumptions(identity_documents=0.05))
    assert (counted.eligible.unit_count, counted.estimate_seconds) == (12, 12 * 4)
    none = estimate(0)
    assert none.estimate_seconds is None and none.basis == "0 images and PDFs look like an identity document"


def test_ocr_allows_for_every_page_not_read_yet():
    """Any of them may be a scan: until text extraction says which, the time ends at all of them."""
    estimate = _ocr(OcrPages(images=3, unread_pages=400, are_images_chosen=True))
    assert (estimate.eligible.certain_units, estimate.eligible.unit_count) == (3, 403)
    assert estimate.low_seconds is not None and estimate.high_seconds is not None
    assert estimate.low_seconds < estimate.high_seconds / 100
    assert estimate.eligible.note == "up to 400 PDF pages, less those text extraction can read, plus 3 images"
    everything = _ocr(OcrPages(pages=400, unread_pages=400, are_images_chosen=True), force=True)
    assert (everything.eligible.certain_units, everything.eligible.unit_count) == (None, 400)


def test_ocr_has_no_time_before_pages_are_counted():
    estimate = _ocr(OcrPages(images=3, uncounted_pdfs=100))
    assert estimate.estimate_seconds is None
    assert "100 PDFs" in estimate.basis


def test_text_steps_allow_for_the_text_ocr_will_add():
    def workload(pages: OcrPages, **options):
        return estimate_workload(
            enrichment_type=EnrichmentType.SELECTOR_EXTRACTION,
            inventory={
                group: {"count": count, "size_bytes": 1}
                for group, count in (("document", 1), ("email", 1), ("image", 5))
            },
            params=options,
            text_sizes={group: TextSize(files=1, bytes=500) for group in ("document", "email")},
            ocr_pages=pages,
        )

    left = workload(OcrPages(scanned=10, read=4))
    assert (left.text_bytes, left.max_text_bytes) == (1_000, 1_000 + 6 * BYTES_PER_PAGE)
    assert workload(OcrPages(scanned=10, are_images_chosen=True, is_over=True)).max_text_bytes is None
    pages = OcrPages(scanned=10, images=5, are_images_chosen=True)
    assert workload(pages, filetype_groups=["email"]).max_text_bytes is None
    assert workload(pages, filetype_groups=["document"]).max_text_bytes == 500 + 10 * BYTES_PER_PAGE
    assert workload(pages, filetype_groups=["image", "email"]).max_text_bytes == 500 + 5 * BYTES_PER_PAGE


def test_images_count_for_text_steps_once_ocr_may_add_text():
    """A folder with nothing but photos still has text to search, unless OCR is left out."""

    def workload(step: EnrichmentType, *, is_over: bool = False, read: int = 0):
        return estimate_workload(
            enrichment_type=step,
            inventory={"image": {"count": 54, "size_bytes": 540, "extensions": {"jpeg": 54}}},
            text_sizes={"jpeg": TextSize(files=read, bytes=read * 100)} if read else {},
            ocr_pages=OcrPages(images=54, read=read, is_over=is_over),
        )

    for step in (EnrichmentType.TEXT_EMBEDDING, EnrichmentType.SELECTOR_EXTRACTION, EnrichmentType.TRANSLATION):
        planned = workload(step)
        assert (planned.certain_units, planned.unit_count, planned.has_files) == (0, 54, True)
        assert not workload(step, is_over=True).has_files
    selectors = workload(EnrichmentType.SELECTOR_EXTRACTION)
    assert (selectors.text_bytes, selectors.max_text_bytes) == (0, 54 * BYTES_PER_PAGE)
    halfway = workload(EnrichmentType.SELECTOR_EXTRACTION, read=20)
    assert (halfway.certain_units, halfway.unit_count) == (20, 54)


def _to_come(*steps: EnrichmentType, inventory=TYPED, stats=None, **assumed):
    files = {step: files_to_read(step) for step in steps}
    return files_to_come(inventory, files=files, stats=stats or {}, assumptions=EstimateAssumptions(**assumed))


def test_emails_and_documents_add_files_only_when_they_are_going_to_be_opened():
    mail = {"email": {"count": 1000, "size_bytes": 1000, "extensions": {"eml": 1000}}}
    texts, images = EnrichmentType.TEXT_EXTRACTION, EnrichmentType.IMAGE_EXTRACTION
    counts = {group: held["count"] for group, held in _to_come(texts, inventory=mail).items()}
    assert counts == {"image": 62, "document": 29, "table": 1}  # 100 files, attached to 5% of the emails

    chained = _to_come(texts, images, inventory=mail, documents_with_images=0.5, images_per_document=4)
    assert chained["image"]["count"] == 62 + 29 * 2
    assert _to_come(images, inventory=mail) == {}


def test_only_what_is_still_to_be_opened_adds_files():
    documents = {"document": {"count": 200, "size_bytes": 1, "extensions": {"pdf": 200}}}

    def images(**counts):
        stats = {EnrichmentType.IMAGE_EXTRACTION: {ProcessingStatus(status): n for status, n in counts.items()}}
        found = _to_come(
            EnrichmentType.IMAGE_EXTRACTION,
            inventory=documents,
            stats=stats,
            documents_with_images=0.5,
            images_per_document=4,
        )
        return found.get("image", {"count": 0})["count"]

    assert images() == 400
    assert images(completed=150, pending=40, processing=10) == 100
    assert images(completed=200) == 0


def test_expected_images_are_counted_as_assumed():
    expected = {"image": {"count": 500, "size_bytes": 0, "extensions": {"png": 500}}}
    inventory = with_expected(INVENTORY, expected)
    faces = estimate_workload(enrichment_type=EnrichmentType.FACE_DETECTION, inventory=inventory, expected=expected)
    assert (faces.unit_count, faces.expected_units, faces.certain_units) == (1500, 500, None)
    texts = estimate_workload(enrichment_type=EnrichmentType.TEXT_EXTRACTION, inventory=inventory, expected=expected)
    assert texts.expected_units == 0
    assert INVENTORY["image"]["count"] == 1000


def test_ocr_reads_the_assumed_share_of_images_until_they_are_scored():
    def ocr(pages: OcrPages, with_text: int | None = None, **options):
        return estimate_workload(
            enrichment_type=EnrichmentType.OCR,
            inventory=INVENTORY,
            params=options,
            ocr_pages=pages,
            candidates=CandidateCounts(images_with_text=with_text),
            assumptions=EstimateAssumptions(images_with_text=0.5),
        )

    unscored = ocr(OcrPages(scanned=24, images=100, expected_images=20))
    assert (unscored.unit_count, unscored.expected_units, unscored.certain_units) == (74, 50, None)
    scored = ocr(OcrPages(scanned=24, images=100, expected_images=20), with_text=7)
    assert (scored.unit_count, scored.expected_units) == (24 + 7 + 10, 10)
    assert ocr(OcrPages(images=100), allImages=True).unit_count == 100


def _findings(step: EnrichmentType, source: EnrichmentWorkload, *, found: int, progress: float, assumptions):
    return findings_workload(
        estimate_workload(enrichment_type=step, inventory=INVENTORY),
        found=found,
        source=estimate_enrichment(workload=source, rate=None, progress=progress),
        assumptions=assumptions,
    )


def test_faces_to_match_follow_from_the_images_not_searched_yet():
    images = estimate_workload(enrichment_type=EnrichmentType.FACE_DETECTION, inventory=INVENTORY)
    assumed = EstimateAssumptions(images_with_faces=0.1, faces_per_image=2)

    def faces(progress: float, *, found: int = 0, assumptions=assumed):
        step = EnrichmentType.FACE_CLUSTERING
        return _findings(step, images, found=found, progress=progress, assumptions=assumptions)

    assert (faces(0).unit_count, faces(0).expected_units) == (200, 200)
    assert (faces(0.5, found=70).unit_count, faces(0.5, found=70).expected_units) == (170, 100)
    assert (faces(1, found=130).unit_count, faces(1, found=130).expected_units) == (130, 0)
    assert not faces(0, assumptions=None).estimable
    assert faces(1, found=130, assumptions=None).unit_count == 130


def test_emblems_to_match_follow_from_the_images_that_look_like_one():
    assumed = EstimateAssumptions(images_with_emblem=0.3)
    images = estimate_workload(
        enrichment_type=EnrichmentType.EMBLEM_DETECTION, inventory=INVENTORY, assumptions=assumed
    )
    assert images.assumed_units == 300
    emblems = _findings(EnrichmentType.EMBLEM_MATCHING, images, found=0, progress=0, assumptions=assumed)
    assert emblems.unit_count == 240


def test_tables_are_counted_by_file():
    inventory = {"table": {"count": 5, "size_bytes": 1, "extensions": {"csv": 3, "xlsx": 1, "db": 1}}}
    tables = estimate_workload(enrichment_type=EnrichmentType.TABLE_EXTRACTION, inventory=inventory)
    assert (tables.unit, tables.unit_count, tables.is_counted) == (WorkUnit.FILE, 4, True)
