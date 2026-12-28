"""Text search API: keyword, semantic or hybrid over every text you can see, one result per text.

The chunk retrieval repository (Postgres or Elasticsearch, per `DATASTORE__*`) ranks chunks, groups them
by text and shows each through one visible copy (`copyCount` / `datasetCount`); see docs/search.md.
"""

import time
from typing import Annotated

from clir.api.deps import TextEmbeddingModelDep
from fastapi import APIRouter, HTTPException, Query
from loguru import logger
from setfitcv.api.deps import ImageEmbeddingModelDep

from cipher.api.deps.access import DatasetAccess, DatasetAccessDep, match_discoverable
from cipher.api.deps.connections import Datastores, DatastoresDep, RequestTransaction, RequestTransactionDep
from cipher.api.deps.datastores import (
    ChunkRetrievalRepositoryDep,
    EntityRepositoryDep,
    EventRepositoryDep,
    FaceRepositoryDep,
    FileRepositoryDep,
    GlobalSearchRepositoryDep,
    MentionRepositoryDep,
    ParallelChunkRetrievalRepositoryDep,
    ParallelImageRepositoryDep,
    SearchRecordRepositoryDep,
    backend_for,
)
from cipher.api.deps.postgres import DatabaseMetricsRepositoryDep
from cipher.api.services.global_search import lanes_applying, run_overview, run_text_search
from cipher.api.services.search import search_chunks
from cipher.api.services.search_assist import PASSAGES, SearchReading, assist, read_search
from cipher.api.settings import settings
from cipher.datastores.base.retrieval import ChunkRetrievalRepository
from cipher.datastores.postgres.repositories.chunk_retrieval import effective_text_ranker
from cipher.datastores.registry import Backend
from cipher.schemas.content.search import (
    ChunkSemanticSearchRequest,
    ChunkTextSearchRequest,
    FiletypeFacet,
    MentionTypeFacet,
    RetrievalConfigInfo,
    SourceFacets,
    SourceValueCount,
)
from cipher.schemas.graph.location import Location
from cipher.schemas.ingestion.dataset import DiscoverableMatches
from cipher.schemas.ingestion.file import File
from cipher.schemas.interaction.global_search import Lane, LaneName, LaneStatus, OverviewResponse, SearchAssist
from cipher.schemas.interaction.search_record import (
    PaginatedSearchHistory,
    SaveSearchRequest,
    SearchRecord,
    SearchRequest,
)

router = APIRouter(
    prefix="/search",
    tags=["search"],
    responses={418: {"description": "I'm a teapot"}},
)


# Full-text-relevant extensions the retrieval layer knows how to use.
_FTS_EXTENSIONS = ("unaccent", "pg_trgm", "pg_bigm", "pgroonga", "pg_search")


@router.get(
    "/config",
    summary="Which store and keyword ranker back chunk search right now",
    response_model_by_alias=True,
)
async def search_config(database: DatabaseMetricsRepositoryDep) -> RetrievalConfigInfo:
    """Report the active retrieval backend and full-text ranker.

    Returns the configured vs. effective keyword ranker and which full-text
    extensions are installed -- so the running configuration is never a guess.
    See docs/search.md and docs/search.md.
    """
    r = settings.retrieval
    backend = backend_for("chunk_retrieval")
    installed = await database.installed_extensions(list(_FTS_EXTENSIONS))
    return RetrievalConfigInfo(
        backend=backend.value,
        text_ranker=r.text_ranker.value,
        text_ranker_effective=(
            effective_text_ranker(r.text_ranker.value, installed=set(installed))
            if backend == Backend.POSTGRES
            else "n/a"
        ),
        installed_extensions=installed,
        graph_expand_entity_cap=r.graph_expand_entity_cap,
    )


@router.get(
    "/source-facets",
    summary="Tags and message states that came with the data, with file counts",
    response_model=SourceFacets,
    response_model_by_alias=True,
)
async def source_facets(
    access: DatasetAccessDep,
    datastore: FileRepositoryDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
) -> SourceFacets:
    """Values for the "from the data" search filters (e.g. Gmail's `promotions`, `spam`), over searchable files."""
    return await datastore.source_facets(dataset_ids=access.scope(dataset_ids))


@router.get(
    "/filetype-facets",
    summary="Filetypes (with their groups) of searchable files or of email attachments, with file counts",
    response_model=list[FiletypeFacet],
    response_model_by_alias=True,
)
async def filetype_facets(
    access: DatasetAccessDep,
    datastore: FileRepositoryDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
    attachments: bool = False,
) -> list[FiletypeFacet]:
    """Choices and counts for the search Type filter, or with `attachments` for the attachment-type filter."""
    return await datastore.filetype_facets(dataset_ids=access.scope(dataset_ids), attachments=attachments)


@router.get(
    "/mention-type-facets",
    summary="Entity types (and selector types) written in the text, with how many texts mention each",
    response_model=list[MentionTypeFacet],
    response_model_by_alias=True,
)
async def mention_type_facets(
    access: DatasetAccessDep,
    mentions: MentionRepositoryDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
) -> list[MentionTypeFacet]:
    """Choices and counts for the search Entity type filter."""
    return await mentions.type_facets(dataset_ids=access.scope(dataset_ids))


@router.get(
    "/language-facets",
    summary="Detected passage languages, with file counts",
    response_model=list[SourceValueCount],
    response_model_by_alias=True,
)
async def language_facets(
    access: DatasetAccessDep,
    datastore: ChunkRetrievalRepositoryDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
) -> list[SourceValueCount]:
    """Values for the search language filter (`cipher detect-language` fills them)."""
    return await datastore.language_facets(dataset_ids=access.scope(dataset_ids))


@router.post(
    "/text",
    summary="BM25 full-text search across documents and emails",
    response_model_by_alias=True,
)
async def search_text(params: ChunkTextSearchRequest, access: DatasetAccessDep, datastore: ChunkRetrievalRepositoryDep):
    """Search chunk text/title by keyword.

    BM25 only ever matches chunks containing a query term, so `has_more`
    naturally goes false once nothing left matches -- no similarity
    threshold needed the way semantic/hybrid search requires one.
    """
    params.filters = access.scoped(params.filters)
    return await datastore.search_text(request=params)


@router.post(
    "/text/discoverable",
    summary="Discoverable datasets you can't open that also match a keyword search (names only)",
    response_model=DiscoverableMatches,
    response_model_by_alias=True,
)
async def search_text_discoverable(
    params: ChunkTextSearchRequest,
    access: DatasetAccessDep,
    stores: DatastoresDep,
    datastore: ChunkRetrievalRepositoryDep,
    transaction: RequestTransactionDep,
) -> DiscoverableMatches:
    """Check each discoverable dataset outside the reader's access for one keyword match.

    Each check runs under row-level security scoped to that one dataset (and the same explicit
    `dataset_ids` filter, which is what Elasticsearch applies), and is reduced here to the dataset's
    name: no result, count or snippet leaves the server. Called after the results render; it
    checks every discoverable dataset, however long that takes. Empty for admins, who already see everything.
    """
    return await _match_discoverable(
        params=params, access=access, stores=stores, datastore=datastore, transaction=transaction
    )


async def _match_discoverable(
    *,
    params: ChunkTextSearchRequest,
    access: DatasetAccess,
    stores: Datastores,
    datastore: ChunkRetrievalRepository,
    transaction: RequestTransaction,
) -> DiscoverableMatches:
    if not (params.query.strip() or params.filters.entity_ids or params.filters.mention_values):
        return DiscoverableMatches()

    async def has_match(dataset_id: str) -> bool:
        one = params.model_copy(
            update={"page": 1, "limit": 1, "filters": params.filters.model_copy(update={"dataset_ids": [dataset_id]})}
        )
        return bool((await datastore.search_text(request=one)).data)

    return await match_discoverable(access=access, stores=stores, transaction=transaction, has_match=has_match)


@router.post(
    "/semantic",
    summary="Semantic search using a natural language query string, across documents and emails",
    response_model_by_alias=True,
)
async def search_semantic(
    params: ChunkTextSearchRequest,
    access: DatasetAccessDep,
    datastore: ChunkRetrievalRepositoryDep,
    model: TextEmbeddingModelDep,
):
    """Embed a query string and perform kNN search -- no pre-computed embedding needed.

    Set `min_similarity` on the request to give pagination a real stopping
    point: kNN otherwise always returns its requested candidate count
    regardless of relevance, so without a threshold `has_more` would stay
    true well past the point where results still match the query.
    """
    params.filters = access.scoped(params.filters)
    if not params.query.strip():
        return await datastore.search_text(request=params)  # nothing to embed: browse
    embedding = await model.infer(text=params.query, task="retrieval")
    if embedding is None:
        raise HTTPException(status_code=503, detail="Embedding model unavailable")

    request = ChunkSemanticSearchRequest.model_validate(
        {**params.model_dump(exclude={"query"}, exclude_none=True), "embedding": embedding}
    )
    return await datastore.search_semantic(request=request)


@router.post(
    "/hybrid",
    summary="Hybrid search using a natural language query string, across documents and emails",
    response_model_by_alias=True,
)
async def search_hybrid(
    params: ChunkTextSearchRequest,
    access: DatasetAccessDep,
    datastore: ChunkRetrievalRepositoryDep,
    model: TextEmbeddingModelDep,
):
    """Embed a query string and run hybrid RRF search -- no pre-computed embedding needed."""
    params.filters = access.scoped(params.filters)
    if not params.query.strip():
        return await datastore.search_text(request=params)  # nothing to embed: browse
    try:
        return await search_chunks(params=params, datastore=datastore, embedding_model=model)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post(
    "/overview",
    summary="Every search lane at once (text, entities, images, files, events, places), laid out by rules",
    response_model=OverviewResponse,
    response_model_by_alias=True,
)
async def search_overview(
    request: SearchRequest,
    access: DatasetAccessDep,
    chunks: ParallelChunkRetrievalRepositoryDep,
    images: ParallelImageRepositoryDep,
    lookups: GlobalSearchRepositoryDep,
    entities: EntityRepositoryDep,
    events: EventRepositoryDep,
    faces: FaceRepositoryDep,
    records: SearchRecordRepositoryDep,
    text_model: TextEmbeddingModelDep,
    image_model: ImageEmbeddingModelDep,
    transaction: RequestTransactionDep,
) -> OverviewResponse:
    """Run every lane in parallel, each under `SEARCH__LANE_BUDGET_MS`, and store the question.

    A lane that misses its budget comes back `timeout` instead of holding the page. The search is
    recorded (or its existing record bumped) for the user; its id is what `/search/[searchId]` uses.
    See docs/search.md.
    """
    started = time.perf_counter()
    record = await records.record(user_id=access.user.id, request=request)
    return await _overview(
        record.id,
        request,
        started,
        access,
        chunks,
        (images, lookups, entities, events, faces),
        text_model,
        image_model,
        records,
        transaction,
    )


@router.post(
    "/history/{search_id}/overview",
    summary="Re-run a stored search (Back/forward, reload) without recording it again",
    response_model=OverviewResponse,
    response_model_by_alias=True,
)
async def rerun_search(
    search_id: str,
    access: DatasetAccessDep,
    chunks: ParallelChunkRetrievalRepositoryDep,
    images: ParallelImageRepositoryDep,
    lookups: GlobalSearchRepositoryDep,
    entities: EntityRepositoryDep,
    events: EventRepositoryDep,
    faces: FaceRepositoryDep,
    records: SearchRecordRepositoryDep,
    text_model: TextEmbeddingModelDep,
    image_model: ImageEmbeddingModelDep,
    transaction: RequestTransactionDep,
) -> OverviewResponse:
    """Same as `/search/overview` for a stored search; datasets are re-checked against current access."""
    started = time.perf_counter()
    record = await _readable(search_id, access, records)
    return await _overview(
        record.id,
        record,
        started,
        access,
        chunks,
        (images, lookups, entities, events, faces),
        text_model,
        image_model,
        records,
        transaction,
    )


@router.get(
    "/history/{search_id}/files",
    summary="More of a search's File names section",
    response_model=Lane[File],
    response_model_by_alias=True,
)
async def search_files_by_name(
    search_id: str,
    access: DatasetAccessDep,
    lookups: GlobalSearchRepositoryDep,
    records: SearchRecordRepositoryDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Lane[File]:
    """Files whose name contains the stored search's text, in its datasets and file types."""
    record = await _readable(search_id, access, records)
    if LaneName.FILES not in lanes_applying(record.filters):
        return Lane(status=LaneStatus.EMPTY)
    return await lookups.files_by_name(
        query=" ".join(record.query.split()),
        dataset_ids=access.scope(record.dataset_ids),
        filetype_groups=record.filters.filetype_groups,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/history/{search_id}/places",
    summary="More of a search's Places section",
    response_model=Lane[Location],
    response_model_by_alias=True,
)
async def search_places_by_name(
    search_id: str,
    access: DatasetAccessDep,
    lookups: GlobalSearchRepositoryDep,
    records: SearchRecordRepositoryDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Lane[Location]:
    """Places whose name contains the stored search's text."""
    record = await _readable(search_id, access, records)
    if LaneName.PLACES not in lanes_applying(record.filters):
        return Lane(status=LaneStatus.EMPTY)
    return await lookups.places_by_name(query=" ".join(record.query.split()), limit=limit, offset=offset)


async def _readable(search_id: str, access, records) -> SearchRecord:
    """The owner's (or, for an admin, anyone's) search. Anyone else gets 404, not 403, so ids reveal nothing."""
    record = await records.get(search_id)
    if record is None or (record.user_id != access.user.id and not access.user.is_admin):
        raise HTTPException(status_code=404, detail="Search not found")
    return record


async def _overview(
    search_id: str,
    request: SearchRequest,
    started: float,
    access,
    chunks,
    repositories,
    text_model,
    image_model,
    records,
    transaction: RequestTransaction,
) -> OverviewResponse:
    images, lookups, entities, events, faces = repositories
    trail = await records.trail(search_id)
    await transaction.commit()  # saves the question; the lanes then take a connection each, so hold none meanwhile
    layout, lanes = await run_overview(
        request=request,
        dataset_ids=access.scope(request.dataset_ids),
        chunks=chunks,
        images=images,
        lookups=lookups,
        entities=entities,
        events=events,
        faces=faces,
        text_model=text_model,
        image_model=image_model,
        budget_ms=settings.search.lane_budget_ms,
    )
    return OverviewResponse(
        search_id=search_id,
        request=SearchRequest.model_validate(request.model_dump()),
        trail=trail,
        layout=layout,
        **{name.value: lane for name, lane in lanes.items()},
        took_ms=round((time.perf_counter() - started) * 1000),
    )


@router.get(
    "/history",
    summary="Your recent searches, most recently run first",
    response_model=PaginatedSearchHistory,
    response_model_by_alias=True,
)
async def search_history(
    access: DatasetAccessDep,
    records: SearchRecordRepositoryDep,
    saved: Annotated[bool | None, Query(description="Only saved (true) or unsaved (false) searches")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PaginatedSearchHistory:
    """Only ever the caller's own searches."""
    return await records.history(user_id=access.user.id, saved=saved, page=page, limit=limit)


@router.put(
    "/history/{search_id}/saved",
    summary="Save one of your searches (kept past pruning), optionally named",
    response_model=SearchRecord,
    response_model_by_alias=True,
)
async def save_search(
    search_id: str, body: SaveSearchRequest, access: DatasetAccessDep, records: SearchRecordRepositoryDep
) -> SearchRecord:
    """Owner only -- an admin can read anyone's search but not save it for them."""
    await _owned(search_id, access, records)
    return await records.set_saved(search_id, saved=True, name=body.name)


@router.delete(
    "/history/{search_id}/saved",
    summary="Unsave one of your searches",
    response_model=SearchRecord,
    response_model_by_alias=True,
)
async def unsave_search(search_id: str, access: DatasetAccessDep, records: SearchRecordRepositoryDep) -> SearchRecord:
    """It goes back to recent searches and is pruned like any other."""
    await _owned(search_id, access, records)
    return await records.set_saved(search_id, saved=False)


async def _owned(search_id: str, access, records) -> SearchRecord:
    record = await records.get(search_id)
    if record is None or record.user_id != access.user.id:
        raise HTTPException(status_code=404, detail="Search not found")
    return record


@router.get(
    "/history/{search_id}",
    summary="One stored search, to re-run it",
    response_model=SearchRecord,
    response_model_by_alias=True,
)
async def get_search(search_id: str, access: DatasetAccessDep, records: SearchRecordRepositoryDep) -> SearchRecord:
    """Private to its owner; admins can read any."""
    return await _readable(search_id, access, records)


@router.post(
    "/history/{search_id}/assist",
    summary="AI answer (for questions) and a suggested narrower search, from the backend's default LLM",
    response_model=SearchAssist,
    response_model_by_alias=True,
)
async def search_assist(
    search_id: str,
    access: DatasetAccessDep,
    records: SearchRecordRepositoryDep,
    chunks: ChunkRetrievalRepositoryDep,
    entities: EntityRepositoryDep,
    mentions: MentionRepositoryDep,
    text_model: TextEmbeddingModelDep,
    transaction: RequestTransactionDep,
) -> SearchAssist:
    """Grounded only in this search's own top passages; the model's part is cached on the record, so Back never re-asks.

    Called by the page *after* it renders the results -- the model is never in front of them.
    """
    record = await _readable(search_id, access, records)
    cached = await records.get_ai(search_id)
    if cached and "names" in cached:
        reading = SearchReading.model_validate(cached)
    else:
        results = await run_text_search(
            request=record,
            dataset_ids=access.scope(record.dataset_ids),
            chunks=chunks,
            text_model=text_model,
            limit=PASSAGES,
        )
        await transaction.commit()
        try:
            reading = await read_search(record=record, results=results.data if results else [])
        except Exception as exc:  # noqa: BLE001 -- any model/provider failure is the same "AI unavailable" to the page
            logger.exception(exc)
            raise HTTPException(status_code=503, detail="The AI model is unavailable right now.") from exc
        await records.save_ai(search_id, reading.model_dump(mode="json", by_alias=False))
    return await assist(record=record, reading=reading, entities=entities, mentions=mentions)
