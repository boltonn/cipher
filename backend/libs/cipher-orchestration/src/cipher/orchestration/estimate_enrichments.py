"""Time estimates for a dataset's analytics, shared by the API and `cipher estimate`.

Wires the staged file inventory, the throughput measured from `enrichment_run` and how far each
analytic already is into the pure functions of `cipher.schemas.ingestion.estimation`.
"""

import math
from collections.abc import Collection
from datetime import UTC, datetime
from typing import Any

from cipher.datastores.base.enrichment import EnrichmentRepository
from cipher.datastores.base.file import FileRepository
from cipher.datastores.postgres.repositories.enrichment_run import PostgresEnrichmentRunRepository
from cipher.schemas.ingestion.enrichment import EnrichmentType, FiletypeSelection
from cipher.schemas.ingestion.estimation import (
    ESTIMATE_ORDER,
    EXPECTED_FILETYPES,
    FINDING_SOURCES,
    SWEEP_STEPS,
    DatasetEnrichmentEstimates,
    EnrichmentEstimate,
    EnrichmentWorkload,
    EstimateAssumptions,
    RunDevice,
    at_pace,
    candidate_scores,
    candidate_workload,
    estimate_enrichment,
    estimate_workload,
    files_to_come,
    findings_workload,
    resolve_rate,
    run_device,
    with_expected,
    work_unit,
)
from cipher.schemas.ingestion.run_plan import step_files, with_files
from cipher.utils.computer import computer_name


async def build_dataset_estimates(
    *,
    dataset_id: str,
    file_repo: FileRepository,
    enrichment_repo: EnrichmentRepository,
    run_repo: PostgresEnrichmentRunRepository,
    only: list[EnrichmentType] | None = None,
    params_by_type: dict[EnrichmentType, dict[str, Any]] | None = None,
    assumptions: EstimateAssumptions | None = None,
    filetype_selection: FiletypeSelection | None = None,
    accelerator: RunDevice = RunDevice.CUDA,
    left_out: Collection[EnrichmentType] = (),
) -> DatasetEnrichmentEstimates:
    """One `EnrichmentEstimate` per analytic (or just `only`), in pipeline order, each on its own device.

    Args:
        dataset_id: The dataset.
        file_repo: Files.
        enrichment_repo: What each analytic has done so far.
        run_repo: Runs, to measure speeds and see which files each was set to read.
        only: Just these analytics.
        params_by_type: Options of the analytics that are planned; the others are taken with their defaults.
        assumptions: What the files are taken to hold where that isn't counted yet; without, that has no time.
        filetype_selection: Limit every analytic to these files.
        accelerator: The device of analytics that accept `--device`.
        left_out: Analytics that aren't going to run: what they would add for the others to read isn't counted.
    """
    planned = params_by_type or {}
    inventory = await file_repo.get_dataset_inventory(dataset_id)
    group_of = {filetype: group for group, held in inventory.items() for filetype in held["extensions"]}
    if assumptions:
        group_of |= {filetype: group for group, filetype in EXPECTED_FILETYPES.items()}
    read_before = await run_repo.filetypes_read(dataset_id=dataset_id, group_of=group_of)
    read_or_queued = await run_repo.filetypes_read(dataset_id=dataset_id, group_of=group_of, include_queued=True)
    step_reads = step_files(
        planned,
        group_of=group_of,
        plan_selection=filetype_selection,
        read_before=read_or_queued,
        others=ESTIMATE_ORDER,
    )
    files = {step: reads.selection for step, reads in step_reads.items() if reads.selection}
    params = {step: with_files(step.value, planned.get(step, {}), selection) for step, selection in files.items()}

    stats = await enrichment_repo.get_enrichment_stats(dataset_id=dataset_id, files=files)
    expected: dict[str, Any] = {}
    if assumptions:
        adding = {step: selection for step, selection in files.items() if step not in left_out}
        expected = files_to_come(inventory, files=adding, stats=stats, assumptions=assumptions)
        inventory = with_expected(inventory, expected)

    text_sizes = await file_repo.get_text_sizes(dataset_id)
    ocr_pages = await file_repo.get_ocr_pages(
        dataset_id, files=files.get(EnrichmentType.OCR), read_before=read_before.get(EnrichmentType.OCR)
    )
    scans, images = files.get(EnrichmentType.OCR), expected.get("image")
    if assumptions and images and scans and scans.reads(EXPECTED_FILETYPES["image"], group="image"):
        to_come = math.ceil(images["count"] * (assumptions.images_with_text if ocr_pages.are_images_chosen else 1))
        ocr_pages.images += to_come
        ocr_pages.expected_images = to_come
    has_ocr_left = EnrichmentType.OCR not in left_out and EnrichmentType.OCR in files and not ocr_pages.is_over
    text_to_come = ocr_pages.model_copy(update={"is_over": not has_ocr_left})
    candidates = await file_repo.count_candidates(
        dataset_id,
        min_scores=candidate_scores(params),
        files=files,
        is_ocr_left=has_ocr_left and bool(ocr_pages.total or ocr_pages.uncounted_pdfs),
    )
    rates = await run_repo.get_rates(computer=computer_name(), params_by_type=params)
    paces = await run_repo.get_live_paces(dataset_id)
    backlogs = await run_repo.get_sweep_backlogs(dataset_id)

    by_step: dict[EnrichmentType, EnrichmentEstimate] = {}
    for step in ESTIMATE_ORDER:
        options = params.get(step, {})
        rate = resolve_rate(
            enrichment_type=step,
            device=run_device(step, accelerator=accelerator, params=options),
            measured=rates,
            params=options,
        )
        workload, progress = EnrichmentWorkload(enrichment_type=step, unit=work_unit(step), has_files=False), 0.0
        files_left = 0
        if step in files:
            workload = estimate_workload(
                enrichment_type=step,
                inventory=inventory,
                params=options,
                text_sizes=text_sizes,
                ocr_pages=ocr_pages if step is EnrichmentType.OCR else text_to_come,
                candidates=candidates,
                assumptions=assumptions,
                expected=expected,
                read_before=read_before.get(step),
            )
            counts = stats.get(step, {})
            queued = sum(counts.values())
            workload = candidate_workload(workload, queued=queued)
            done = counts.get("completed", 0) + counts.get("skipped", 0)
            files_left = queued - done
            progress = done / (queued + workload.new_units + workload.expected_units) if queued else 0.0
            if (
                step is EnrichmentType.OCR
                and progress
                and ocr_pages.total
                and not (progress == 1 and ocr_pages.is_over)
            ):
                progress = min(ocr_pages.read / ocr_pages.total, 1.0)  # a PDF without scans takes no time
            if source := FINDING_SOURCES.get(step):
                workload = findings_workload(
                    workload, found=backlogs[step].count, source=by_step[source], assumptions=assumptions
                )
            if step in SWEEP_STEPS:
                progress = 0.0 if backlogs[step].is_new or workload.expected_units else 1.0
        estimate = estimate_enrichment(workload=workload, rate=rate, progress=progress)
        if step in paces:
            estimate = at_pace(estimate, seconds_left=files_left * paces[step])
        estimate.filetype_selection = step_reads[step].selection
        estimate.left_out_by = step_reads[step].left_out_by
        by_step[step] = estimate

    return DatasetEnrichmentEstimates(
        dataset_id=dataset_id,
        is_staged=bool(inventory),
        accelerator=accelerator,
        date_generated=datetime.now(UTC),
        items=[estimate for step, estimate in by_step.items() if not only or step in only],
    )
