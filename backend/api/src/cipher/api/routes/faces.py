from io import BytesIO
from typing import Annotated

from face.api.deps import FaceModelDep
from face.utils.align import landmarks_turn
from fastapi import APIRouter, Depends, HTTPException, Query, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from PIL import Image as PILImage
from pydantic import Field

from cipher.api.deps.access import DatasetAccess, DatasetAccessDep, match_discoverable, require_content_access
from cipher.api.deps.authentication import CurrentUserDep
from cipher.api.deps.connections import DatastoresDep, RequestTransactionDep
from cipher.api.deps.datastores import FaceMatchRepositoryDep, FaceRepositoryDep, FileRepositoryDep, GraphRepositoryDep
from cipher.api.deps.postgres import FaceSimilaritySearchFormParametersDep
from cipher.api.utils import PRIVATE_IMMUTABLE, download_uri, resized_image_response
from cipher.datastores.base.face import FaceRepository
from cipher.datastores.base.file import FileRepository
from cipher.schemas._base.base import BaseModel
from cipher.schemas._base.exceptions import ValidationError
from cipher.schemas.identity.face import (
    DEFAULT_FACE_SIMILARITY,
    BaseFaceSearchParameters,
    Face,
    FaceAssignment,
    FaceBoundingBox,
    FaceBulkAssignment,
    FaceDiscoverableRequest,
    FaceEmbedding,
    FaceIdKnnSearchRequest,
    FaceLandmark,
    FaceRejection,
    FaceRejectionResult,
    FaceRepresentativeUpdate,
    FaceSimilaritySearchParameters,
    FaceSimilaritySearchRequest,
    PaginatedFaceSimilarityResponse,
    PaginatedFacesResponse,
    face_annotation_to_face_create,
)
from cipher.schemas.identity.face_match import (
    FaceMatch,
    FaceMatchReview,
    FaceMatchSearchParameters,
    FaceMatchStatus,
    PaginatedFaceMatchesResponse,
)
from cipher.schemas.ingestion.dataset import DiscoverableMatches
from cipher.utils.images import open_upright

router = APIRouter(
    prefix="/faces",
    tags=["faces"],
    responses={418: {"description": "I'm a teapot"}},
)

# Per-face crop thumbnail, so a grid of face cards loads ~10 KB images instead
# of each pulling the full source photo. A face's crop never changes, so the
# response is immutably cacheable -- the browser keeps it (never a shared cache), no server-side cache.
_THUMBNAIL_MAX_PX = 320
_THUMBNAIL_PAD_FACTOR = 0.4  # matches the frontend's face-crop padding
_THUMBNAIL_CACHE_HEADERS = {"Cache-Control": PRIVATE_IMMUTABLE}


def _padded_pixel_crop(bbox: FaceBoundingBox, img_w: int, img_h: int) -> tuple[int, int, int, int]:
    """`(left, top, right, bottom)` px box around the face, padded and clamped to the image."""
    pad_x = bbox.width * _THUMBNAIL_PAD_FACTOR
    pad_y = bbox.height * _THUMBNAIL_PAD_FACTOR
    left = max(0.0, bbox.x - pad_x)
    top = max(0.0, bbox.y - pad_y)
    right = min(1.0, bbox.x + bbox.width + pad_x)
    bottom = min(1.0, bbox.y + bbox.height + pad_y)
    return int(left * img_w), int(top * img_h), int(right * img_w), int(bottom * img_h)


def _jpeg_response(img: PILImage.Image, *, quality: int) -> Response:
    """An immutably cacheable JPEG: a face's image and crop never change."""
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return Response(buf.getvalue(), media_type="image/jpeg", headers=_THUMBNAIL_CACHE_HEADERS)


class DetectedFace(BaseModel):
    """A face detected in an uploaded photo, not yet persisted."""

    bounding_box: FaceBoundingBox
    landmarks: list[FaceLandmark]
    confidence: float = Field(ge=0, le=1)
    embedding: FaceEmbedding


class FaceMatchResolution(BaseModel):
    """Analyst decision on a candidate match; `reviewed_by` is filled in server-side."""

    status: FaceMatchStatus
    review_note: str | None = None


async def _require_faces(
    *,
    face_ids: list[str],
    access: DatasetAccess,
    datastore: FaceRepository,
    file_datastore: FileRepository,
) -> None:
    """404 when none of the faces is visible, 403 unless every face's source image is in a dataset the user can see."""
    if access.dataset_ids is not None:
        image_ids = await datastore.get_image_ids(face_ids)
        if face_ids and not image_ids:
            raise HTTPException(status_code=404, detail="Face not found")
        await require_content_access(sha256s=image_ids, access=access, file_datastore=file_datastore)


async def require_face(
    id: str, access: DatasetAccessDep, datastore: FaceRepositoryDep, file_datastore: FileRepositoryDep
) -> None:
    """Route dependency: the `{id}` face must be visible to the user."""
    await _require_faces(face_ids=[id], access=access, datastore=datastore, file_datastore=file_datastore)


FaceAccessDep = Annotated[None, Depends(require_face)]


@router.get(
    "/matches",
    summary="List candidate face-to-person matches",
    response_model=PaginatedFaceMatchesResponse,
    response_model_by_alias=True,
)
async def get_face_matches(
    params: Annotated[FaceMatchSearchParameters, Depends()],
    access: DatasetAccessDep,
    datastore: FaceMatchRepositoryDep,
    face_datastore: FaceRepositoryDep,
    file_datastore: FileRepositoryDep,
):
    """List candidate matches, e.g. a face's pending 'potential matches' for review.

    Non-admins must name the face (`faceId`), whose source image must be in one of their datasets.
    """
    if params.face_id:
        await _require_faces(
            face_ids=[params.face_id], access=access, datastore=face_datastore, file_datastore=file_datastore
        )
    elif access.dataset_ids is not None:
        raise HTTPException(status_code=403, detail="Listing face matches requires a faceId.")
    return await datastore.list_matches(request=params)


@router.patch(
    "/matches/{id}",
    summary="Resolve a candidate match (confirm or reject)",
    response_model=FaceMatch,
    response_model_by_alias=True,
)
async def resolve_face_match(
    id: str,
    resolution: FaceMatchResolution,
    access: DatasetAccessDep,
    datastore: FaceMatchRepositoryDep,
    face_datastore: FaceRepositoryDep,
    file_datastore: FileRepositoryDep,
    graph_datastore: GraphRepositoryDep,
):
    """Confirm or reject a candidate match. Confirming assigns the face to the person."""
    existing = await datastore.get_match_by_id(match_id=id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"Face match not found: {id}")
    await _require_faces(
        face_ids=[existing.face_id], access=access, datastore=face_datastore, file_datastore=file_datastore
    )
    match = await datastore.resolve_match(
        match_id=id,
        review=FaceMatchReview(
            status=resolution.status, reviewed_by=access.user.id, review_note=resolution.review_note
        ),
    )
    if match is None:
        raise HTTPException(status_code=404, detail=f"Face match not found: {id}")

    # A confirm or reject changes which people this face's photo places together,
    # so refresh the `appears_in_photo_with` edges for that image right away.
    await graph_datastore.recompute_face_cooccurrence_for_faces([match.face_id])
    return match


@router.post(
    "/reject",
    summary="Mark faces as not a face (bulk), auto-rejecting similar ones",
    response_model=FaceRejectionResult,
    response_model_by_alias=True,
)
async def reject_faces(
    body: FaceRejection,
    access: DatasetAccessDep,
    datastore: FaceRepositoryDep,
    file_datastore: FileRepositoryDep,
    graph_datastore: GraphRepositoryDep,
):
    """Mark detector false positives (e.g. a cat) so they drop out of search, matching and the graph.

    The rejected faces also become negative exemplars: unassigned faces at least
    `min_similarity` similar are auto-rejected too, and so are future detections.
    """
    await _require_faces(face_ids=body.face_ids, access=access, datastore=datastore, file_datastore=file_datastore)
    updated = await datastore.reject_faces(body.face_ids, reviewed_by=access.user.id)
    auto_rejected_ids = []
    if body.reject_similar:
        auto_rejected_ids = await datastore.auto_reject_similar(
            exemplar_ids=body.face_ids, min_similarity=body.min_similarity
        )
    await graph_datastore.recompute_face_cooccurrence_for_faces([*body.face_ids, *auto_rejected_ids])
    return FaceRejectionResult(updated=updated, auto_rejected=len(auto_rejected_ids))


@router.post(
    "/unreject",
    summary="Undo not-a-face on faces (bulk)",
    response_model=FaceRejectionResult,
    response_model_by_alias=True,
)
async def unreject_faces(
    body: FaceRejection, access: DatasetAccessDep, datastore: FaceRepositoryDep, file_datastore: FileRepositoryDep
):
    """Restore faces; automatic rejections no remaining exemplar supports are released too."""
    await _require_faces(face_ids=body.face_ids, access=access, datastore=datastore, file_datastore=file_datastore)
    updated = await datastore.unreject_faces(body.face_ids, min_similarity=body.min_similarity)
    return FaceRejectionResult(updated=updated)


@router.get("/{id}", summary="Get face by ID", response_model=Face, dependencies=[FaceAccessDep])
async def get_face_by_id(id: str, datastore: FaceRepositoryDep):
    """Get a single face by its ID."""
    face = await datastore.get_face_by_id(face_id=id)
    if face is None:
        raise HTTPException(status_code=404, detail=f"Face not found: {id}")
    return face


@router.get("/{id}/view", summary="Download the source image a face was detected in", dependencies=[FaceAccessDep])
async def download_face_source_image(
    id: str,
    datastore: FaceRepositoryDep,
    max_side: Annotated[
        int | None,
        Query(alias="maxSide", ge=256, le=8192, description="Resize so the longer side fits; omit for the original"),
    ] = None,
):
    """Download the source image a face was detected in: the original file, or a JPEG resized to `maxSide`."""
    uri_info = await datastore.get_face_uri(face_id=id)
    if uri_info is None:
        raise HTTPException(status_code=404, detail=f"Face not found: {id}")
    file_bytes = await run_in_threadpool(download_uri, uri_info.uri)
    if max_side is None:
        return Response(content=file_bytes, media_type=uri_info.mime_type)
    return await run_in_threadpool(
        resized_image_response,
        file_bytes,
        max_side=max_side,
        cache_control=_THUMBNAIL_CACHE_HEADERS["Cache-Control"],
    )


@router.get("/{id}/thumbnail", summary="Small JPEG crop of just the face", dependencies=[FaceAccessDep])
async def get_face_thumbnail(
    id: str,
    datastore: FaceRepositoryDep,
    size: Annotated[int, Query(ge=64, le=1024, description="Longer side of the crop in pixels")] = _THUMBNAIL_MAX_PX,
):
    """Padded, downscaled crop of the face region.

    Cropped on demand (no server-side cache) and returned with an immutable
    `Cache-Control`, so the browser holds onto it. Cheap enough to render a
    whole grid of these; use `/{id}/view` when the full source image is
    actually needed (e.g. the face detail view).
    """
    face = await datastore.get_face_by_id(face_id=id)
    if face is None:
        raise HTTPException(status_code=404, detail=f"Face not found: {id}")
    uri_info = await datastore.get_face_uri(face_id=id)
    if uri_info is None:
        raise HTTPException(status_code=404, detail=f"Face source image not found: {id}")

    img = open_upright(download_uri(uri_info.uri))
    face_img = img.crop(_padded_pixel_crop(face.bounding_box, img.width, img.height))
    landmarks = [landmark.model_dump() for landmark in face.landmarks]
    if turn := landmarks_turn(landmarks, width=img.width, height=img.height):
        face_img = face_img.rotate(turn, expand=True)
    face_img.thumbnail((size, size))
    return _jpeg_response(face_img, quality=80)


@router.post(
    "",
    summary="Get paginated list of faces",
    response_model=PaginatedFacesResponse,
    response_model_by_alias=True,
)
async def get_faces(params: BaseFaceSearchParameters, access: DatasetAccessDep, datastore: FaceRepositoryDep):
    """Get all faces, optionally filtered by image/person/quality, with pagination."""
    params.datasets = access.scope(params.datasets)
    return await datastore.search_faces(request=params)


@router.get(
    "/search/{id}",
    summary="Find faces similar to an existing face by ID",
    response_model=PaginatedFaceSimilarityResponse,
    response_model_by_alias=True,
    dependencies=[FaceAccessDep],
)
async def similarity_search_faces_by_id(
    id: str,
    # Query() (not Depends()) so list-valued filters (person_ids) are parsed from
    # repeated query params -- Depends() silently drops them.
    params: Annotated[FaceSimilaritySearchParameters, Query()],
    access: DatasetAccessDep,
    datastore: FaceRepositoryDep,
):
    """Find faces similar to an existing face, e.g. to propose identity clusters."""
    params.datasets = access.scope(params.datasets)
    request = FaceIdKnnSearchRequest(face_id=id, **params.model_dump())
    return await datastore.search_similar_faces(request=request)


@router.post(
    "/detect",
    summary="Detect faces in an uploaded photo without persisting anything",
    response_model=list[DetectedFace],
    response_model_by_alias=True,
)
async def detect_faces_in_upload(file: UploadFile, model: FaceModelDep):
    """Detect all faces in an uploaded photo, ranked by descending confidence.

    Used to let the caller pick which face to act on (search/create-person)
    before committing to it, when more than one face is found.
    """
    img_bytes = await file.read()
    img = open_upright(img_bytes)
    annotations = await model.infer_async(img)

    detected = []
    for annotation in annotations:
        if annotation["embedding"] is None:
            continue
        face_create = face_annotation_to_face_create(annotation, image_id="")
        detected.append(
            DetectedFace(
                bounding_box=face_create.bounding_box,
                landmarks=face_create.landmarks,
                confidence=annotation["confidence"],
                embedding=annotation["embedding"],
            )
        )
    detected.sort(key=lambda f: f.confidence, reverse=True)
    return detected


@router.post(
    "/search/embedding",
    summary="Find faces similar to a raw embedding vector",
    response_model=PaginatedFaceSimilarityResponse,
    response_model_by_alias=True,
)
async def similarity_search_faces_by_embedding(
    request: FaceSimilaritySearchRequest, access: DatasetAccessDep, datastore: FaceRepositoryDep
):
    """Find faces similar to an embedding, e.g. one chosen from /faces/detect."""
    request.datasets = access.scope(request.datasets)
    return await datastore.search_similar_faces(request=request)


@router.post(
    "/search/image",
    summary="Find faces similar to an uploaded photo",
    response_model=PaginatedFaceSimilarityResponse,
    response_model_by_alias=True,
)
async def similarity_search_faces_by_upload(
    file: UploadFile,
    params: FaceSimilaritySearchFormParametersDep,
    access: DatasetAccessDep,
    datastore: FaceRepositoryDep,
    model: FaceModelDep,
):
    """Detect the most prominent face in an uploaded photo and find similar faces."""
    params.datasets = access.scope(params.datasets)
    img_bytes = await file.read()
    img = open_upright(img_bytes)
    annotations = await model.infer_async(img)
    if not annotations:
        raise HTTPException(status_code=404, detail="No face detected in uploaded image")

    best = max(annotations, key=lambda a: a["confidence"])
    request = FaceSimilaritySearchRequest.model_validate(
        {**params.model_dump(exclude_none=True), "embedding": best["embedding"]}
    )
    return await datastore.search_similar_faces(request=request)


@router.post(
    "/search/discoverable",
    summary="Discoverable datasets you can't open with a face like this one (names only)",
    response_model=DiscoverableMatches,
    response_model_by_alias=True,
)
async def similarity_search_faces_discoverable(
    request: FaceDiscoverableRequest,
    access: DatasetAccessDep,
    stores: DatastoresDep,
    datastore: FaceRepositoryDep,
    file_datastore: FileRepositoryDep,
    transaction: RequestTransactionDep,
) -> DiscoverableMatches:
    """A dataset counts when it holds a face at least as similar as the face-matching threshold.

    Nothing about the face found -- crop, score, count -- leaves the server.
    """
    embedding = request.embedding
    if request.face_id is not None:
        await _require_faces(
            face_ids=[request.face_id], access=access, datastore=datastore, file_datastore=file_datastore
        )
        face = await datastore.get_face_by_id(request.face_id)
        embedding = face.embedding if face else None
    if embedding is None:
        raise HTTPException(status_code=422, detail="Give faceId (of an embedded face) or embedding")
    min_similarity = max(request.min_similarity or 0.0, DEFAULT_FACE_SIMILARITY)
    params = request.model_dump(exclude={"face_id", "embedding", "datasets", "page", "limit", "min_similarity"})

    async def has_match(dataset_id: str) -> bool:
        one = FaceSimilaritySearchRequest.model_validate(
            {
                **params,
                "embedding": embedding,
                "datasets": [dataset_id],
                "page": 1,
                "limit": 1,
                "min_similarity": min_similarity,
            }
        )
        return bool((await datastore.search_similar_faces(request=one)).data)

    return await match_discoverable(access=access, stores=stores, transaction=transaction, has_match=has_match)


@router.patch(
    "/{id}/assign", summary="Assign (or unassign) a face to a person", response_model=Face, dependencies=[FaceAccessDep]
)
async def assign_face(
    id: str,
    assignment: FaceAssignment,
    datastore: FaceRepositoryDep,
    graph_datastore: GraphRepositoryDep,
    user: CurrentUserDep,
):
    """Assign a face to a person, or clear its assignment when person_id is None.

    Taking a face off a person keeps a rejected match for that pair, so the decision isn't lost.
    """
    face = await datastore.assign_person(face_id=id, assignment=assignment, reviewed_by=user.id)
    if face is None:
        raise HTTPException(status_code=404, detail=f"Face not found: {id}")
    await graph_datastore.recompute_face_cooccurrence_for_faces([id])
    return face


@router.post("/assign", summary="Assign (or unassign) many faces to one person", response_model=int)
async def assign_faces(
    body: FaceBulkAssignment,
    access: DatasetAccessDep,
    datastore: FaceRepositoryDep,
    file_datastore: FileRepositoryDep,
    graph_datastore: GraphRepositoryDep,
) -> int:
    """Bulk form of `PATCH /faces/{id}/assign`; returns how many faces were updated."""
    await _require_faces(face_ids=body.face_ids, access=access, datastore=datastore, file_datastore=file_datastore)
    assignment = FaceAssignment(**body.model_dump(exclude={"face_ids"}))
    updated = 0
    for face_id in body.face_ids:
        if await datastore.assign_person(face_id=face_id, assignment=assignment, reviewed_by=access.user.id):
            updated += 1
    await graph_datastore.recompute_face_cooccurrence_for_faces(body.face_ids)
    return updated


@router.patch(
    "/{id}/representative",
    summary="Mark or unmark a face as representative/primary for its person",
    response_model=Face,
    dependencies=[FaceAccessDep],
)
async def set_face_representative(id: str, data: FaceRepresentativeUpdate, datastore: FaceRepositoryDep):
    """Curate which of a person's assigned faces are used as reference faces."""
    try:
        face = await datastore.set_representative(face_id=id, data=data)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if face is None:
        raise HTTPException(status_code=404, detail=f"Face not found or not assigned to a person: {id}")
    return face


@router.delete("/{id}", summary="Delete face by ID", dependencies=[FaceAccessDep])
async def delete_face(id: str, datastore: FaceRepositoryDep, graph_datastore: GraphRepositoryDep) -> bool:
    """Delete a face by its ID."""
    face = await datastore.get_face_by_id(face_id=id)
    deleted = await datastore.delete_face(face_id=id)
    if deleted and face is not None:
        await graph_datastore.recompute_face_cooccurrence_for_images([face.image_id])
    return deleted
