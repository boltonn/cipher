"""Time estimates for a dataset's analytics, shared by the API and `cipher estimate`.

Wires the staged file inventory, the throughput measured from `enrichment_run` and how far each
analytic already is into the pure functions of `cipher.schemas.ingestion.estimation`.
"""

from datetime import UTC, datetime
from typing import Any

from cipher.datastores.base.dataset import DatasetRepository
from cipher.datastores.base.enrichment import EnrichmentRepository
from cipher.datastores.base.file import FileRepository
from cipher.datastores.postgres.repositories.enrichment_run import PostgresEnrichmentRunRepository
from cipher.schemas.ingestion.enrichment import EnrichmentType, FiletypeSelection
from cipher.schemas.ingestion.estimation import (
    ESTIMATE_ORDER,
    DatasetEnrichmentEstimates,
    EnrichmentEstimate,
    EnrichmentWorkload,
    RunDevice,
    at_pace,
    candidate_scores,
    candidate_workload,
    estimate_enrichment,
    estimate_workload,
    resolve_rate,
    run_device,
    work_unit,
)
from cipher.schemas.ingestion.run_plan import step_files, with_files
from cipher.utils.computer import computer_name


async def build_dataset_estimates(
    *,
    dataset_id: str,
    dataset_repo: DatasetRepository,
    file_repo: FileRepository,
    enrichment_repo: EnrichmentRepository,
    run_repo: PostgresEnrichmentRunRepository,
    only: list[EnrichmentType] | None = None,
    params_by_type: dict[EnrichmentType, dict[str, Any]] | None = None,
    assumed_shares: dict[EnrichmentType, float] | None = None,
    filetype_selection: FiletypeSelection | None = None,
    accelerator: RunDevice = RunDevice.CUDA,
    is_ocr_planned: bool = True,
) -> DatasetEnrichmentEstimates:
    """One `EnrichmentEstimate` per analytic (or just `only`), in pipeline order, each on its own device.

    Args:
        dataset_id: The dataset.
        dataset_repo: Datasets.
        file_repo: Files.
        enrichment_repo: What each analytic has done so far.
        run_repo: Runs, to measure speeds and see which files each was set to read.
        only: Just these analytics.
        params_by_type: Options of the analytics that are planned; the others are taken with their defaults.
        assumed_shares: The share of its files the user expects an analytic to read, until they are counted.
        filetype_selection: Limit every analytic to these files.
        accelerator: The device of analytics that accept `--device`.
        is_ocr_planned: False leaves out the text OCR would add: the time to read it, and the IDs found in it.
    """
    planned = params_by_type or {}
    staging = await dataset_repo.get_staging_summary(dataset_id)
    inventory = await file_repo.get_dataset_inventory(dataset_id)
    group_of = {filetype: group for group, held in inventory.items() for filetype in held["extensions"]}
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

    text_sizes = await file_repo.get_text_sizes(dataset_id)
    ocr_pages = await file_repo.get_ocr_pages(
        dataset_id, files=files.get(EnrichmentType.OCR), read_before=read_before.get(EnrichmentType.OCR)
    )
    has_ocr_left = is_ocr_planned and EnrichmentType.OCR in files and not ocr_pages.is_over
    text_to_come = ocr_pages.model_copy(update={"is_over": not has_ocr_left})
    candidates = await file_repo.count_candidates(
        dataset_id,
        min_scores=candidate_scores(params),
        files=files,
        is_ocr_left=has_ocr_left and bool(ocr_pages.total or ocr_pages.uncounted_pdfs),
    )
    rates = await run_repo.get_rates(computer=computer_name(), params_by_type=params)
    stats = await enrichment_repo.get_enrichment_stats(dataset_id=dataset_id, files=files)
    paces = await run_repo.get_live_paces(dataset_id)

    items: list[EnrichmentEstimate] = []
    for step in ESTIMATE_ORDER:
        if only and step not in only:
            continue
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
                assumed_share=(assumed_shares or {}).get(step),
                read_before=read_before.get(step),
            )
            counts = stats.get(step, {})
            queued = sum(counts.values())
            workload = candidate_workload(workload, queued=queued)
            done = counts.get("completed", 0) + counts.get("skipped", 0)
            files_left = queued - done
            progress = done / (queued + workload.new_units) if queued else 0.0
            if (
                step is EnrichmentType.OCR
                and progress
                and ocr_pages.total
                and not (progress == 1 and ocr_pages.is_over)
            ):
                progress = min(ocr_pages.read / ocr_pages.total, 1.0)  # a PDF without scans takes no time
        estimate = estimate_enrichment(workload=workload, rate=rate, progress=progress)
        if step in paces:
            estimate = at_pace(estimate, seconds_left=files_left * paces[step])
        estimate.filetype_selection = step_reads[step].selection
        estimate.left_out_by = step_reads[step].left_out_by
        items.append(estimate)

    return DatasetEnrichmentEstimates(
        dataset_id=dataset_id,
        is_staged=staging.is_staged,
        accelerator=accelerator,
        date_generated=datetime.now(UTC),
        items=items,
    )
