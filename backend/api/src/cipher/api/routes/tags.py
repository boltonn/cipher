"""Tag provenance: who or what put each tag on a target."""

from typing import Annotated

import numpy as np
from clir.api.deps import TextEmbeddingModelDep
from fastapi import APIRouter, Query

from cipher.api.deps.access import DatasetAccessDep, require_content_access
from cipher.api.deps.authentication import CurrentUserDep
from cipher.api.deps.datastores import (
    FileRepositoryDep,
    TagRepositoryDep,
)
from cipher.api.deps.postgres import FileDatastoreDep, TagDatastoreDep
from cipher.schemas.interaction.tag import (
    TagDefinition,
    TagDefinitionCreate,
    TagDefinitionUpdate,
    TagLabelAuthorsRequest,
    TagPublic,
    TagSimilar,
    TagSimilarRequest,
    TagStats,
    TagStepStatus,
    TagTargetType,
)

router = APIRouter(prefix="/tags", tags=["tags"])

SIMILAR_TAG_SCORE = 0.5
_tag_vectors: dict[str, np.ndarray] = {}


def _tag_text(name: str, description: str) -> str:
    return f"{name.replace('_', ' ')}: {description}".strip(": ")


@router.get(
    "",
    summary="Who or what tagged a target",
    response_model=list[TagPublic],
    response_model_by_alias=True,
)
async def list_tags(
    target_type: Annotated[TagTargetType, Query(alias="targetType")],
    target_id: Annotated[str, Query(alias="targetId", description="sha256 for content; entity / event id otherwise")],
    access: DatasetAccessDep,
    file_datastore: FileRepositoryDep,
    datastore: TagRepositoryDep,
) -> list[TagPublic]:
    """Every user's and model's decision on the target's tags, newest first (content needs dataset access)."""
    if target_type == TagTargetType.CONTENT:
        await require_content_access(sha256s=[target_id], access=access, file_datastore=file_datastore)
    return await datastore.list_for_target(target_type=target_type, target_id=target_id)


@router.get("/names", summary="Tag names in use, most used first", response_model=list[str])
async def list_tag_names(
    target_type: Annotated[TagTargetType, Query(alias="targetType")],
    datastore: TagRepositoryDep,
    query: Annotated[str | None, Query(description="Substring to match")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[str]:
    """Suggestions for tag pickers and filters."""
    return await datastore.names(target_type=target_type, query=query, limit=limit)


@router.get(
    "/definitions",
    summary="The tag vocabulary for a kind of target, with descriptions",
    response_model=list[TagDefinition],
    response_model_by_alias=True,
)
async def list_tag_definitions(
    target_type: Annotated[TagTargetType, Query(alias="targetType")], datastore: TagDatastoreDep
) -> list[TagDefinition]:
    """Built-in tags, tags analysts described, then other names in use; most used first."""
    return await datastore.definitions(target_type=target_type)


@router.post(
    "/definitions",
    summary="Add a described tag to the vocabulary",
    response_model=TagDefinition,
    response_model_by_alias=True,
    status_code=201,
)
async def create_tag_definition(
    body: TagDefinitionCreate, user: CurrentUserDep, datastore: TagDatastoreDep
) -> TagDefinition:
    """409 when a tag of that name (ignoring case) already exists for the target kind."""
    return await datastore.define(body, user_id=user.id)


@router.post(
    "/definitions/similar",
    summary="Described tags that mean about the same as one being written",
    response_model=list[TagSimilar],
    response_model_by_alias=True,
)
async def similar_tag_definitions(
    body: TagSimilarRequest, model: TextEmbeddingModelDep, datastore: TagDatastoreDep
) -> list[TagSimilar]:
    """Compares name + description with every described tag of the kind (vectors cached per text); best first."""
    described = [d for d in await datastore.definitions(target_type=body.target_type) if d.description]
    texts = [_tag_text(d.name, d.description or "") for d in described]
    missing = [
        text for text in dict.fromkeys([_tag_text(body.name, body.description), *texts]) if text not in _tag_vectors
    ]
    for text, vector in zip(missing, await model.encode_passages(missing), strict=True):
        _tag_vectors[text] = np.asarray(vector) / np.linalg.norm(vector)
    query = _tag_vectors[_tag_text(body.name, body.description)]
    scored = [
        TagSimilar(
            name=d.name, description=d.description or "", icon=d.icon, score=round(float(query @ _tag_vectors[text]), 3)
        )
        for d, text in zip(described, texts, strict=True)
    ]
    return sorted((s for s in scored if s.score >= SIMILAR_TAG_SCORE), key=lambda s: -s.score)[:5]


@router.patch("/definitions", summary="Change how a described tag is shown (its icon)", status_code=204)
async def update_tag_definition(body: TagDefinitionUpdate, _user: CurrentUserDep, datastore: TagDatastoreDep) -> None:
    """404 for built-in tags (their icons live in code) and names nobody described."""
    await datastore.update_definition(body)


@router.get(
    "/steps",
    summary="Where the steps a target's tags start stand on it",
    response_model=list[TagStepStatus],
    response_model_by_alias=True,
)
async def list_tag_steps(
    target_type: Annotated[TagTargetType, Query(alias="targetType")],
    target_id: Annotated[str, Query(alias="targetId")],
    access: DatasetAccessDep,
    file_datastore: FileRepositoryDep,
    datastore: TagDatastoreDep,
) -> list[TagStepStatus]:
    """E.g. `identity_document`: copies waiting for identity document reading and copies already read."""
    if target_type == TagTargetType.CONTENT:
        await require_content_access(sha256s=[target_id], access=access, file_datastore=file_datastore)
    return await datastore.step_status(target_type=target_type, target_id=target_id, dataset_ids=access.scope(None))


@router.get(
    "/stats",
    summary="How each tag is used: analyst labels, model coverage, and yours",
    response_model=list[TagStats],
    response_model_by_alias=True,
)
async def tag_stats(access: DatasetAccessDep, datastore: TagRepositoryDep) -> list[TagStats]:
    """Counts only, across every dataset (tag names are already shared vocabulary)."""
    return await datastore.stats(user_id=access.user.id)


@router.post(
    "/label-authors",
    summary="Other users who labelled a tag on these targets",
    response_model=list[str],
)
async def list_label_authors(
    body: TagLabelAuthorsRequest,
    access: DatasetAccessDep,
    file_datastore: FileDatastoreDep,
    datastore: TagRepositoryDep,
) -> list[str]:
    """Display names of other users whose labels clearing `tag` would remove -- for a confirmation prompt."""
    if body.target_type == TagTargetType.CONTENT:
        await require_content_access(sha256s=body.target_ids, access=access, file_datastore=file_datastore)
    return await datastore.label_authors(
        target_type=body.target_type, target_ids=body.target_ids, tag=body.tag, exclude_user_id=access.user.id
    )
