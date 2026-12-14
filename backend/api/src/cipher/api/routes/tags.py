"""Tag provenance: who or what put each tag on a target."""

from typing import Annotated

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
    TagLabelAuthorsRequest,
    TagPublic,
    TagStats,
    TagStepStatus,
    TagTargetType,
)

router = APIRouter(prefix="/tags", tags=["tags"])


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
