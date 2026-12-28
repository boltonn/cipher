import asyncio
import shlex
import shutil
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile
from loguru import logger
from upath import UPath

from cipher.api.deps.access import DatasetAccessDep, DatasetIdDep, invalidate_access
from cipher.api.deps.authentication import AdminUserDep, CurrentUserDep
from cipher.api.deps.connections import RequestTransaction, RequestTransactionDep
from cipher.api.deps.datastores import (
    ChunkRetrievalRepositoryDep,
    CommentRepositoryDep,
    DatasetProfileRepositoryDep,
    DatasetRepositoryDep,
    FileRepositoryDep,
    UserRepositoryDep,
)
from cipher.api.deps.github import GithubClientDep, OptionalGithubClientDep
from cipher.api.deps.postgres import EnrichmentRepositoryDep, EnrichmentRunRepositoryDep
from cipher.api.services.filetype_selection import check_filetype_selections
from cipher.api.services.search_assist import brief as write_brief
from cipher.api.settings import settings
from cipher.orchestration.estimate_enrichments import build_dataset_estimates
from cipher.schemas._base.exceptions import EntityAlreadyExistsError, EntityNotFoundError
from cipher.schemas.ingestion.dataset import (
    Dataset,
    DatasetCreate,
    DatasetKind,
    DatasetPublic,
    DatasetsRequest,
    DatasetStagingSummary,
    DatasetStatsRequest,
    DatasetStatsResponse,
    DatasetUpdate,
    DatasetUploadResult,
    DeckCreate,
    PaginatedDatasetsResponse,
)
from cipher.schemas.ingestion.dataset_profile import DatasetProfile
from cipher.schemas.ingestion.dataset_request import (
    ANALYTIC_COMMANDS,
    AnalyticRequest,
    DatasetRequest,
    DatasetRequestConfig,
    DatasetRequestResult,
    EnrichmentRequest,
    EnrichmentRequestResult,
)
from cipher.schemas.ingestion.enrichment import EnrichmentType
from cipher.schemas.ingestion.estimation import (
    ESTIMATE_ORDER,
    DatasetEnrichmentEstimates,
    RunDevice,
    format_duration,
    total_estimate_seconds,
)
from cipher.schemas.ingestion.file import FileBrowserRequest, FileBrowserResponse
from cipher.schemas.ingestion.run_plan import STAGING_RUN, EstimateRequest, PlanStep, plan_step_rows, step_command
from cipher.schemas.ingestion.user import User
from cipher.schemas.interaction.comment import CommentableType
from cipher.schemas.interaction.global_search import DatasetBrief
from cipher.utils.uri import is_local, local_path, to_uri
from cipher.utils.version import code_version

router = APIRouter(
    prefix="/datasets",
    tags=["datasets"],
    responses={418: {"description": "I'm a teapot"}},
)


@router.post(
    "",
    summary="Create a new dataset",
    response_model=Dataset,
    response_model_by_alias=True,
    dependencies=[AdminUserDep],
)
async def create_dataset(dataset: DatasetCreate, datastore: DatasetRepositoryDep) -> Dataset:
    """Admin: create a new dataset (everyone else files a dataset request)."""
    return await datastore.add_dataset(dataset)


@router.post("/decks", summary="Create a deck", response_model=Dataset, response_model_by_alias=True)
async def create_deck(
    deck: DeckCreate,
    user: CurrentUserDep,
    datastore: DatasetRepositoryDep,
    users: UserRepositoryDep,
    transaction: RequestTransactionDep,
) -> Dataset:
    """Create a deck (a dataset of curated knowledge, no files); you become its first member."""
    if await datastore.get_by_name(deck.name) is not None:
        raise EntityAlreadyExistsError("Dataset", "name", deck.name)
    created = await datastore.add_dataset(
        DatasetCreate(name=deck.name, description=deck.description, kind=DatasetKind.DECK)
    )
    await users.grant_dataset_access(user_id=user.id, dataset_ids=[created.id])
    transaction.after_commit(partial(invalidate_access, user_id=user.id))
    return created


@router.post("/uploads", summary="Create a dataset from uploaded files", response_model=DatasetUploadResult)
async def upload_dataset(
    files: list[UploadFile],
    user: CurrentUserDep,
    datastore: DatasetRepositoryDep,
    users: UserRepositoryDep,
    runs: EnrichmentRunRepositoryDep,
    name: Annotated[str, Form(min_length=1, max_length=255)],
    transaction: RequestTransactionDep,
    description: Annotated[str | None, Form()] = None,
) -> DatasetUploadResult:
    """Store the files under `UPLOADS_URI/<dataset id>/`, make you the dataset's first member, and queue staging.

    Staging only loads and types the files; an admin queues the analytics on the dataset's processing page.
    """
    total = sum(file.size or 0 for file in files)
    if total > settings.max_upload_gib * 1024**3:
        raise HTTPException(
            status_code=413,
            detail=f"Uploads hold at most {settings.max_upload_gib:g} GiB; stage bigger ones from disk.",
        )
    if await datastore.get_by_name(name) is not None:
        raise EntityAlreadyExistsError("Dataset", "name", name)
    await transaction.commit()  # copying can take minutes: hold no transaction meanwhile
    dataset = DatasetCreate(name=name, description=description)
    folder = to_uri(settings.uploads_uri) / dataset.id
    await asyncio.to_thread(_store_uploads, files, folder=folder)
    created = await datastore.add_dataset(dataset)
    if created.id != dataset.id:  # someone took the name while the files were copied
        raise EntityAlreadyExistsError("Dataset", "name", name)
    await users.grant_dataset_access(user_id=user.id, dataset_ids=[created.id])
    transaction.after_commit(partial(invalidate_access, user_id=user.id))
    uri = str(local_path(folder)) if is_local(folder) else f"{str(folder).rstrip('/')}/"
    plan_id = await runs.create_plan(
        dataset_id=created.id,
        steps=plan_step_rows([PlanStep(step_type=STAGING_RUN, parameters={"uri": uri})]),
        note="Uploaded files",
        queued_by=user.id,
        approved_on=code_version(),
    )
    return DatasetUploadResult(dataset=created, file_count=len(files), uri=uri, plan_id=plan_id)


def _store_uploads(files: list[UploadFile], *, folder: UPath) -> None:
    """Write each upload under `folder` by its own name (`name (2).ext` when two share one)."""
    if is_local(folder):
        local_path(folder).mkdir(parents=True, exist_ok=True)
    taken: set[str] = set()
    for file in files:
        original = Path(file.filename or "unnamed").name or "unnamed"
        stored, copy = original, 1
        while stored in taken:
            copy += 1
            stored = f"{Path(original).stem} ({copy}){Path(original).suffix}"
        taken.add(stored)
        with (folder / stored).open("wb") as out:
            shutil.copyfileobj(file.file, out, length=1 << 20)


# Briefs for multi-dataset selections (in memory, lost on restart); a single dataset's is saved on its profile row.
_merged_briefs: dict[tuple[str, ...], DatasetBrief] = {}


async def _brief(
    access, datastore, dataset_ids: list[str] | None, transaction: RequestTransaction, *, regenerate: bool
) -> DatasetBrief:
    profile = await datastore.get_merged(dataset_ids=access.scope(dataset_ids))
    if profile.file_count == 0:
        raise HTTPException(status_code=404, detail="No profiled files to summarize")
    single = profile.dataset_ids[0] if len(profile.dataset_ids) == 1 else None
    key = tuple(profile.dataset_ids)
    cached = (await datastore.get_brief(single) if single else _merged_briefs.get(key)) if not regenerate else None
    if cached is None:
        await transaction.commit()
        try:
            cached = (await write_brief(profile)).model_copy(update={"date_generated": datetime.now(UTC)})
        except Exception as exc:  # noqa: BLE001 -- any model/provider failure is the same "AI unavailable" to the page
            logger.exception(exc)
            raise HTTPException(status_code=503, detail="The AI model is unavailable right now.") from exc
        if single:
            await datastore.save_brief(single, cached.model_dump(mode="json"))
        else:
            _merged_briefs[key] = cached
    brief = DatasetBrief.model_validate(cached)
    is_outdated = bool(brief.date_generated and profile.date_computed and profile.date_computed > brief.date_generated)
    return brief.model_copy(update={"is_outdated": is_outdated})


# -- requests: filed as GitHub issues for an admin to act on. Declared before `/{id}` so
#    `/datasets/requests` isn't read as a dataset id.


def _commands_block(analytics: list[AnalyticRequest], *, dataset_id: str) -> list[str]:
    """The requested analytics as `cipher` commands, prerequisites first, ready to paste."""
    ordered = sorted(
        (a for a in analytics if a.enrichment_type in ANALYTIC_COMMANDS),
        key=lambda a: (
            ESTIMATE_ORDER.index(a.enrichment_type) if a.enrichment_type in ESTIMATE_ORDER else len(ESTIMATE_ORDER)
        ),
    )
    if not ordered:
        return []
    return [
        "",
        "### Commands",
        "",
        "```bash",
        *(
            shlex.join(["cipher", *step_command(a.enrichment_type.value, a.parameters, dataset_id=dataset_id)])
            for a in ordered
        ),
        "```",
    ]


def _render_issue_body(*, request: DatasetRequest, requester: str) -> str:
    """Render the issue body.

    Analytics are a wishlist for whoever ingests the dataset, not a run
    trigger -- there's no file inventory yet to size a time estimate against,
    so none is attempted here (see `docs/pipeline.md`).
    """
    lines = [
        "### Dataset request",
        "",
        f"- **Name:** {request.name}",
        f"- **Dataset ID:** `{request.dataset_id}`",
        f"- **Requested by:** {requester}",
        "",
        "### Description",
        "",
        request.description.strip() if request.description else "_None provided._",
        "",
        "### Analytics wanted once ingested",
        "",
    ]
    if not request.analytics:
        lines.append("_None specified._")
    for analytic in request.analytics:
        lines.append(f"- **{analytic.enrichment_type.value}**")
        for key, value in analytic.parameters.items():
            lines.append(f"  - `{key}`: `{value}`")
    lines += _commands_block(request.analytics, dataset_id=request.dataset_id)

    lines += ["", "---", "_Filed via the Cipher dataset request form._"]
    return "\n".join(lines)


@router.get(
    "/requests",
    summary="Whether dataset requests are configured, and where issues are filed",
    response_model=DatasetRequestConfig,
    response_model_by_alias=True,
)
async def get_dataset_request_config(client: OptionalGithubClientDep) -> DatasetRequestConfig:
    """Report the target repo + issues link, or `configured=False` if GitHub isn't set up."""
    if client is None:
        return DatasetRequestConfig(configured=False)
    return DatasetRequestConfig(configured=True, repo=client.repo, issues_url=client.issues_url)


@router.post(
    "/requests",
    summary="File a dataset request as a GitHub issue",
    response_model=DatasetRequestResult,
    response_model_by_alias=True,
)
async def create_dataset_request(
    request: DatasetRequest, user: CurrentUserDep, client: GithubClientDep
) -> DatasetRequestResult:
    """Create a GitHub issue for a dataset request and return its number/URL."""
    check_filetype_selections((item.enrichment_type.value, item.parameters) for item in request.analytics)
    requester = f"{user.name} <{user.email}>" if user.email else user.name
    issue = await client.create_issue(
        title=f"Dataset request: {request.name}",
        body=_render_issue_body(request=request, requester=requester),
    )
    return DatasetRequestResult(
        issue_number=issue["number"],
        issue_url=issue["html_url"],
        issues_url=client.issues_url,
    )


def _render_enrichment_body(
    *, request: EnrichmentRequest, dataset_name: str, requester: str, estimates: DatasetEnrichmentEstimates
) -> str:
    """Render an enrichment request, quoting each analytic's current progress and ETA."""
    by_type = {item.enrichment_type: item for item in estimates.items}
    lines = [
        "### Enrichment request",
        "",
        f"- **Dataset:** {dataset_name} (`{request.dataset_id}`)",
        f"- **Requested by:** {requester}",
        "",
        "### Why",
        "",
        request.note.strip() if request.note else "_None provided._",
        "",
        "### Analytics",
        "",
        "| Analytic | Device | Eligible | Done | Estimate |",
        "|---|---|---|---|---|",
    ]
    for analytic in request.analytics:
        estimate = by_type.get(analytic.enrichment_type)
        if estimate is None:
            lines.append(f"| `{analytic.enrichment_type.value}` | | | | |")
            continue
        eligible = (
            f"{estimate.eligible.unit_count} {estimate.eligible.unit.value}" if estimate.eligible.estimable else "n/a"
        )
        eta = format_duration(estimate.estimate_seconds) if estimate.estimate_seconds is not None else estimate.basis
        lines.append(
            f"| `{analytic.enrichment_type.value}` | {estimate.device.value} | {eligible} "
            f"| {round(estimate.progress * 100)}% | {eta} |"
        )
    requested = [by_type[a.enrichment_type] for a in request.analytics if a.enrichment_type in by_type]
    lines += ["", f"**Total (sequential):** {format_duration(total_estimate_seconds(requested))}"]

    tuned = [a for a in request.analytics if a.parameters]
    if tuned:
        lines += ["", "### Parameters", ""]
        for analytic in tuned:
            lines.append(f"- **{analytic.enrichment_type.value}**")
            lines += [f"  - `{key}`: `{value}`" for key, value in analytic.parameters.items()]
    lines += _commands_block(request.analytics, dataset_id=request.dataset_id)

    lines += ["", "---", "_Filed from the Cipher dataset page._"]
    return "\n".join(lines)


@router.post(
    "/requests/enrichments",
    summary="Request more analytics on a loaded dataset",
    response_model=EnrichmentRequestResult,
    response_model_by_alias=True,
)
async def create_enrichment_request(
    request: EnrichmentRequest,
    access: DatasetAccessDep,
    client: OptionalGithubClientDep,
    dataset_datastore: DatasetRepositoryDep,
    file_datastore: FileRepositoryDep,
    enrichment_datastore: EnrichmentRepositoryDep,
    run_datastore: EnrichmentRunRepositoryDep,
) -> EnrichmentRequestResult:
    """Render the request as a GitHub issue; file it when GitHub is configured, else return it to copy."""
    access.require(request.dataset_id)
    user = access.user
    check_filetype_selections((item.enrichment_type.value, item.parameters) for item in request.analytics)
    dataset = await dataset_datastore.get_dataset_by_id(dataset_id=request.dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail=f"Dataset not found: {request.dataset_id}")
    estimates = await build_dataset_estimates(
        dataset_id=request.dataset_id,
        dataset_repo=dataset_datastore,
        file_repo=file_datastore,
        enrichment_repo=enrichment_datastore,
        run_repo=run_datastore,
        only=[a.enrichment_type for a in request.analytics],
        params_by_type={a.enrichment_type: a.parameters for a in request.analytics},
    )
    requester = f"{user.name} <{user.email}>" if user.email else user.name
    title = f"Enrichment request: {dataset.name}"
    body = _render_enrichment_body(request=request, dataset_name=dataset.name, requester=requester, estimates=estimates)
    if client is None:
        return EnrichmentRequestResult(title=title, body=body)
    issue = await client.create_issue(title=title, body=body)
    return EnrichmentRequestResult(title=title, body=body, issue_number=issue["number"], issue_url=issue["html_url"])


@router.get(
    "/profile/brief",
    summary="AI summary of what's in these datasets, plus starting searches",
    response_model=DatasetBrief,
    response_model_by_alias=True,
)
async def get_dataset_brief(
    access: DatasetAccessDep,
    datastore: DatasetProfileRepositoryDep,
    transaction: RequestTransactionDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
) -> DatasetBrief:
    """From the precomputed profile only (no file contents); written once, then saved until regenerated."""
    return await _brief(access, datastore, dataset_ids, transaction, regenerate=False)


@router.post(
    "/profile/brief",
    summary="Write a fresh AI summary of these datasets, replacing the saved one",
    response_model=DatasetBrief,
    response_model_by_alias=True,
)
async def regenerate_dataset_brief(
    access: DatasetAccessDep,
    datastore: DatasetProfileRepositoryDep,
    transaction: RequestTransactionDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
) -> DatasetBrief:
    """Re-read the current profile; the saved summary otherwise survives profile recomputes."""
    return await _brief(access, datastore, dataset_ids, transaction, regenerate=True)


@router.get(
    "/profile",
    summary="What's in these datasets: composition, timeline, key people and places (the dataset page's overview)",
    response_model=DatasetProfile,
    response_model_by_alias=True,
)
async def get_dataset_profile(
    access: DatasetAccessDep,
    datastore: DatasetProfileRepositoryDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
) -> DatasetProfile:
    """Merged precomputed profiles; datasets never profiled are listed in `unprofiledDatasetIds`."""
    return await datastore.get_merged(dataset_ids=access.scope(dataset_ids))


@router.get(
    "/{id}",
    summary="Get dataset by ID",
    response_model=DatasetPublic,
    response_model_by_alias=True,
)
async def get_dataset_by_id(id: str, access: DatasetAccessDep, datastore: DatasetRepositoryDep) -> DatasetPublic:
    """A dataset you're a member of, or a discoverable one (with `hasAccess=false`, nothing else opens)."""
    dataset = await datastore.get_dataset_by_id(dataset_id=id)
    has_access = access.can_read(id)
    if dataset is None or not (has_access or dataset.is_discoverable):
        access.require(id)
        raise EntityNotFoundError(entity_name="Dataset", identifier=id)
    return DatasetPublic(**dataset.model_dump(), has_access=has_access)


@router.get(
    "",
    summary="Get all datasets",
    response_model=PaginatedDatasetsResponse,
    response_model_by_alias=True,
)
async def get_datasets(
    params: Annotated[DatasetsRequest, Depends()], access: DatasetAccessDep, datastore: DatasetRepositoryDep
):
    """Datasets you're a member of, open ones and discoverable ones (`hasAccess` tells them apart), paginated."""
    readable = None if access.dataset_ids is None else access.dataset_ids | access.open_ids
    return await datastore.get_datasets(request=params, accessible_ids=readable)


@router.get(
    "/{id}/users",
    summary="List a dataset's members",
    response_model=list[User],
    response_model_by_alias=True,
    dependencies=[AdminUserDep],
)
async def get_dataset_users(id: DatasetIdDep, user_datastore: UserRepositoryDep) -> list[User]:
    """Admin: users with explicit membership in a dataset (admins can see it too, without being listed)."""
    return await user_datastore.get_dataset_users(dataset_id=id)


@router.get(
    "/{id}/stats",
    summary="Get aggregate file stats for a dataset",
    response_model=DatasetStatsResponse,
    response_model_by_alias=True,
)
async def get_dataset_stats(
    id: DatasetIdDep,
    params: Annotated[DatasetStatsRequest, Depends()],
    datastore: DatasetRepositoryDep,
):
    """Get a dataset's file stats: totals, filetype breakdowns, and a load-time histogram."""
    if await datastore.get_dataset_by_id(dataset_id=id) is None:
        raise HTTPException(status_code=404, detail=f"Dataset not found: {id}")
    return await datastore.get_dataset_stats(dataset_id=id, request=params)


@router.get(
    "/{id}/staging",
    summary="Whether a dataset has finished staging, plus its filetype inventory",
    response_model=DatasetStagingSummary,
    response_model_by_alias=True,
)
async def get_dataset_staging(id: DatasetIdDep, datastore: DatasetRepositoryDep):
    """Staging status + per-`filetype_group` counts/sizes -- the basis for enrichment estimates."""
    if await datastore.get_dataset_by_id(dataset_id=id) is None:
        raise HTTPException(status_code=404, detail=f"Dataset not found: {id}")
    return await datastore.get_staging_summary(dataset_id=id)


@router.get(
    "/{id}/enrichment-estimates",
    summary="Rough wall-time estimate per enrichment for a dataset",
    response_model=DatasetEnrichmentEstimates,
    response_model_by_alias=True,
)
async def get_dataset_enrichment_estimates(
    id: DatasetIdDep,
    datasets: DatasetRepositoryDep,
    files: FileRepositoryDep,
    enrichments: EnrichmentRepositoryDep,
    runs: EnrichmentRunRepositoryDep,
    accelerator: RunDevice = RunDevice.CUDA,
):
    """Per-enrichment ETA from the staged inventory + measured throughput, each on the device it runs on.

    `accelerator` only applies to analytics that accept `--device` (text/image embedding, face detection).
    """
    if await datasets.get_dataset_by_id(dataset_id=id) is None:
        raise HTTPException(status_code=404, detail=f"Dataset not found: {id}")
    return await build_dataset_estimates(
        dataset_id=id,
        accelerator=accelerator,
        dataset_repo=datasets,
        file_repo=files,
        enrichment_repo=enrichments,
        run_repo=runs,
    )


@router.post(
    "/{id}/enrichment-estimates",
    summary="The same estimates, for steps with their own options",
    response_model=DatasetEnrichmentEstimates,
    response_model_by_alias=True,
)
async def estimate_steps(
    id: DatasetIdDep,
    request: EstimateRequest,
    datasets: DatasetRepositoryDep,
    files: FileRepositoryDep,
    enrichments: EnrichmentRepositoryDep,
    runs: EnrichmentRunRepositoryDep,
):
    """Every analytic's estimate, with the options given for `steps` (as `POST /runs/plans` takes them) and defaults.

    Each reads what the plan's filter and the analytics it builds on leave it, as it would when run.
    """
    if await datasets.get_dataset_by_id(dataset_id=id) is None:
        raise HTTPException(status_code=404, detail=f"Dataset not found: {id}")
    check_filetype_selections(
        ((step.step_type, step.parameters) for step in request.steps), plan_selection=request.filetype_selection
    )
    return await build_dataset_estimates(
        dataset_id=id,
        dataset_repo=datasets,
        file_repo=files,
        enrichment_repo=enrichments,
        run_repo=runs,
        params_by_type={
            EnrichmentType(step.step_type): step.parameters
            for step in request.steps
            if step.step_type in EnrichmentType
        },
        assumed_shares={
            EnrichmentType(step.step_type): step.assumed_share
            for step in request.steps
            if step.assumed_share is not None
        },
        filetype_selection=request.filetype_selection,
        is_ocr_planned=request.is_ocr_planned,
    )


@router.get(
    "/{id}/browse",
    summary="Browse a dataset's files and folders",
    response_model=FileBrowserResponse,
    response_model_by_alias=True,
)
async def browse_dataset_files(
    id: DatasetIdDep,
    params: Annotated[FileBrowserRequest, Depends()],
    dataset_datastore: DatasetRepositoryDep,
    file_datastore: FileRepositoryDep,
):
    """Browse a dataset's files, optionally scoped to a folder path, paginated (max 100 entries per page)."""
    if await dataset_datastore.get_dataset_by_id(dataset_id=id) is None:
        raise HTTPException(status_code=404, detail=f"Dataset not found: {id}")
    return await file_datastore.browse_directory(dataset_id=id, req=params)


@router.delete(
    "/{id}",
    summary="Delete dataset by ID",
    response_model=bool,
    response_model_by_alias=True,
    dependencies=[AdminUserDep],
)
async def delete_dataset(
    id: str,
    datastore: DatasetRepositoryDep,
    enrichment_datastore: EnrichmentRepositoryDep,
    comment_datastore: CommentRepositoryDep,
    text_chunk_datastore: ChunkRetrievalRepositoryDep,
) -> bool:
    """Admin: delete a dataset and everything scoped to it.

    Most child records (files, extracted text, images, faces) cascade via
    FK when the dataset row goes. Enrichment and comment rows don't -- both
    reference their parent polymorphically (no real FK, since either can
    point at files, messages, faces, persons, etc.) -- so they are purged
    here first. Search chunks are detached, not deleted: a text another
    dataset also holds keeps its chunks.
    """
    deleted_enrichments = await enrichment_datastore.delete_by_dataset_files(dataset_id=id)
    deleted_comments = await comment_datastore.delete_by_commentable(
        commentable_type=CommentableType.DATASET, commentable_id=id
    )
    deleted_chunks = await text_chunk_datastore.detach_dataset(dataset_id=id)
    logger.info(
        f"Purged {deleted_enrichments} enrichments, {deleted_comments} comments, "
        f"{deleted_chunks} search chunks for dataset {id} before delete"
    )
    return await datastore.delete_dataset(dataset_id=id)


@router.put("/{id}", summary="Add or update a dataset", response_model=Dataset, dependencies=[AdminUserDep])
async def update_dataset(id: str, data: DatasetUpdate, datastore: DatasetRepositoryDep) -> Dataset:
    """Admin: add or update a dataset."""
    logger.info(f"Updating dataset {id} with data: {data}")
    return await datastore.update_dataset(dataset_id=id, data=data)
