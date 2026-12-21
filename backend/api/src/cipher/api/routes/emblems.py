"""Emblems: logos, crests and seals, their owners (organizations and club groups) and owner proposals."""

from io import BytesIO
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.concurrency import run_in_threadpool

from cipher.api.deps.access import DatasetAccessDep
from cipher.api.deps.authentication import CurrentUserDep
from cipher.api.deps.connections import SessionDep
from cipher.api.utils import PRIVATE_IMMUTABLE, download_uri
from cipher.datastores.postgres.repositories.emblem import PostgresEmblemRepository
from cipher.schemas.identity.emblem import (
    WHOLE_IMAGE,
    Emblem,
    EmblemAssignRequest,
    EmblemClustersResponse,
    EmblemIdsRequest,
    EmblemMatchSearchRequest,
    EmblemReviewRequest,
    EmblemSearchRequest,
    PaginatedEmblemMatches,
    PaginatedEmblems,
    PaginatedEmblemSuggestions,
)
from cipher.utils.images import open_upright

router = APIRouter(prefix="/emblems", tags=["emblems"])


def _repository(session: SessionDep) -> PostgresEmblemRepository:
    return PostgresEmblemRepository(session=session)


EmblemRepositoryDep = Annotated[PostgresEmblemRepository, Depends(_repository)]


async def _writable(repository: PostgresEmblemRepository, access: DatasetAccessDep, emblem_ids: list[str]) -> None:
    """404 unless every emblem is visible; 403 unless the user is a member of one of each one's datasets."""
    emblems = await repository.get(emblem_ids)
    if len(emblems) != len(set(emblem_ids)):
        raise HTTPException(status_code=404, detail="Emblem not found")
    for emblem in emblems:
        access.require_any(emblem.dataset_ids)


@router.get("", summary="List emblems", response_model=PaginatedEmblems, response_model_by_alias=True)
async def list_emblems(
    params: Annotated[EmblemSearchRequest, Query()], repository: EmblemRepositoryDep
) -> PaginatedEmblems:
    """Emblems by status (assigned, unassigned, rejected) or owner, most-seen first."""
    emblems, total = await repository.search(params)
    return PaginatedEmblems(data=emblems, total=total, page=params.page, limit=params.limit)


@router.get(
    "/unidentified",
    summary="Unidentified emblems grouped into look-alike marks",
    response_model=EmblemClustersResponse,
    response_model_by_alias=True,
)
async def list_unidentified(
    repository: EmblemRepositoryDep,
    datasets: Annotated[list[str] | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 24,
) -> EmblemClustersResponse:
    """Unassigned emblems that look alike, one group per mark, most-seen first."""
    clusters = await repository.clusters(datasets=datasets)
    return EmblemClustersResponse(data=clusters[(page - 1) * limit : page * limit], total=len(clusters))


@router.get(
    "/matches", summary="List owner proposals", response_model=PaginatedEmblemMatches, response_model_by_alias=True
)
async def list_matches(
    params: Annotated[EmblemMatchSearchRequest, Query()], repository: EmblemRepositoryDep
) -> PaginatedEmblemMatches:
    """Proposed owners for emblems (by name read in the emblem, or by appearance), best first."""
    matches, total = await repository.search_matches(params)
    return PaginatedEmblemMatches(data=matches, total=total, page=params.page, limit=params.limit)


@router.get(
    "/suggestions",
    summary="Owner proposals, one per look-alike group and owner",
    response_model=PaginatedEmblemSuggestions,
    response_model_by_alias=True,
)
async def list_suggestions(
    repository: EmblemRepositoryDep,
    datasets: Annotated[list[str] | None, Query()] = None,
    entity_id: Annotated[str | None, Query(alias="entityId", description="Only proposals for this owner")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 24,
) -> PaginatedEmblemSuggestions:
    """Copies of one mark proposed for one owner come as one suggestion, accepted or rejected together."""
    suggestions = await repository.suggestions(datasets=datasets, entity_id=entity_id)
    return PaginatedEmblemSuggestions(
        data=suggestions[(page - 1) * limit : page * limit], total=len(suggestions), page=page, limit=limit
    )


@router.get("/{id}/thumbnail", summary="Small image of just the emblem")
async def get_thumbnail(
    id: str,
    repository: EmblemRepositoryDep,
    size: Annotated[int, Query(ge=32, le=1024, description="Longer side in pixels")] = 240,
) -> Response:
    """The emblem's crop of its image (the whole image for a logo file), downscaled; immutably cacheable."""
    [emblem] = await repository.get([id]) or [None]
    uri = await repository.file_uri(emblem) if emblem else None
    if emblem is None or uri is None:
        raise HTTPException(status_code=404, detail=f"Emblem not found: {id}")
    image = open_upright(await run_in_threadpool(download_uri, uri))
    if emblem.bounding_box != WHOLE_IMAGE:
        box, pad = emblem.bounding_box, 0.04
        image = image.crop(
            (
                int(max(0.0, box["x"] - pad * box["width"]) * image.width),
                int(max(0.0, box["y"] - pad * box["height"]) * image.height),
                int(min(1.0, box["x"] + (1 + pad) * box["width"]) * image.width),
                int(min(1.0, box["y"] + (1 + pad) * box["height"]) * image.height),
            )
        )
    image.thumbnail((size, size))
    has_alpha = image.mode in ("RGBA", "LA", "P")
    out = BytesIO()
    image.save(out, format="PNG" if has_alpha else "JPEG", **({} if has_alpha else {"quality": 85}))
    return Response(
        out.getvalue(),
        media_type="image/png" if has_alpha else "image/jpeg",
        headers={"Cache-Control": PRIVATE_IMMUTABLE},
    )


@router.post("/matches/review", summary="Accept or reject owner proposals")
async def review_matches(
    request: EmblemReviewRequest, user: CurrentUserDep, repository: EmblemRepositoryDep
) -> dict[str, int]:
    """Accepting assigns the emblem to that owner (and rejects its other proposals)."""
    reviewed = await repository.review(request.match_ids, is_accepted=request.is_accepted, user_id=user.id)
    await repository.session.commit()
    return {"reviewed": reviewed}


@router.get("/avatars", summary="Owners' avatar emblems")
async def list_avatars(
    repository: EmblemRepositoryDep, entity_ids: Annotated[list[str], Query(alias="entityIds")]
) -> dict[str, str]:
    """`{owner id: emblem id}` of each owner's primary emblem (its picture: `/emblems/{id}/thumbnail`)."""
    return await repository.primary_emblem_ids(entity_ids)


@router.post("/assign", summary="Assign emblems to an organization or club")
async def assign_emblems(
    request: EmblemAssignRequest,
    user: CurrentUserDep,
    access: DatasetAccessDep,
    repository: EmblemRepositoryDep,
) -> dict[str, int]:
    """Assign emblems to an owner; they become reference emblems for finding its other emblems."""
    await _writable(repository, access, request.emblem_ids)
    if not await repository.is_owner(request.entity_id):
        raise HTTPException(status_code=422, detail="Emblems belong to an organization or a club group")
    assigned = await repository.assign(request.emblem_ids, entity_id=request.entity_id, user_id=user.id)
    await repository.session.commit()
    return {"assigned": assigned}


@router.post("/unassign", summary="Take emblems off their owners")
async def unassign_emblems(
    request: EmblemIdsRequest, access: DatasetAccessDep, repository: EmblemRepositoryDep
) -> dict[str, int]:
    """Back to unidentified."""
    await _writable(repository, access, request.emblem_ids)
    unassigned = await repository.unassign(request.emblem_ids)
    await repository.session.commit()
    return {"unassigned": unassigned}


@router.post("/reject", summary="Mark emblems as not an emblem of interest")
async def reject_emblems(
    request: EmblemIdsRequest,
    user: CurrentUserDep,
    access: DatasetAccessDep,
    repository: EmblemRepositoryDep,
) -> dict[str, int]:
    """Not an emblem (or a third-party mark such as an app-store badge); `match-emblems` rejects look-alikes."""
    await _writable(repository, access, request.emblem_ids)
    rejected = await repository.reject(request.emblem_ids, user_id=user.id)
    await repository.session.commit()
    return {"rejected": rejected}


@router.post("/unreject", summary="Undo not an emblem")
async def unreject_emblems(
    request: EmblemIdsRequest, access: DatasetAccessDep, repository: EmblemRepositoryDep
) -> dict[str, int]:
    """Back to unidentified."""
    await _writable(repository, access, request.emblem_ids)
    restored = await repository.unreject(request.emblem_ids)
    await repository.session.commit()
    return {"restored": restored}


@router.post(
    "/{id}/primary", summary="Make an emblem its owner's avatar", response_model=Emblem, response_model_by_alias=True
)
async def set_primary(
    id: str, access: DatasetAccessDep, repository: EmblemRepositoryDep
) -> Emblem:
    """The owner's picture across the app."""
    await _writable(repository, access, [id])
    if not await repository.set_primary(id):
        raise HTTPException(status_code=422, detail="Assign the emblem to an owner first")
    await repository.session.commit()
    [emblem] = await repository.get([id])
    return emblem
