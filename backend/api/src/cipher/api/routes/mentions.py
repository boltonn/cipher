from collections import defaultdict
from typing import Annotated

from fastapi import APIRouter, Query
from pyselectors import normalize_selector

from cipher.api.deps.access import DatasetAccessDep, DatasetIdsQueryDep, MentionDep
from cipher.api.deps.authentication import CurrentUserDep
from cipher.api.deps.datastores import EntityMatchRepositoryDep, FileRepositoryDep, MentionRepositoryDep
from cipher.api.deps.postgres import (
    EntityDatastoreDep,
    ExtractedTextDatastoreDep,
    GraphDatastoreDep,
    MentionDatastoreDep,
)
from cipher.datastores.postgres.utils import normalize_name
from cipher.orchestration.correct_text import normalized_value_for
from cipher.schemas._base.exceptions import EntityNotFoundError, ValidationError
from cipher.schemas.graph.entity import EntityCreate, EntitySortField
from cipher.schemas.graph.entity_match import (
    NameGroupAmbiguityRequest,
    NameGroupInQueue,
    PaginatedResolveQueueResponse,
)
from cipher.schemas.graph.entity_resolution import EntityMatchRef, MentionResolution
from cipher.schemas.graph.location import LocationCreate
from cipher.schemas.graph.mention import (
    MANUAL_EXTRACTOR,
    DismissNameGroupRequest,
    DismissNameGroupsRequest,
    Mention,
    MentionCreate,
    MentionedType,
    MentionResolve,
    MentionSearchParameters,
    MentionUpdate,
    NamedPersonFiles,
    PaginatedMentionsResponse,
    PaginatedNameGroupFilesResponse,
    RenameNameGroupRequest,
    RenameNameGroupResult,
    ResolveNameGroupRequest,
    ResolveNameGroupResult,
    ResolveNameGroupsRequest,
    ResolveNameGroupsResult,
)
from cipher.schemas.graph.ontology import EntitySource, EntityType, MentionSource, guess_actor_type
from cipher.schemas.graph.organization import OrganizationCreate
from cipher.schemas.graph.selector import SelectorCreate
from cipher.schemas.interaction.tag import TagSource

router = APIRouter(prefix="/mentions", tags=["mentions"])


_DETAIL_CREATE_MODEL = {
    EntityType.ORGANIZATION: OrganizationCreate,
    EntityType.LOCATION: LocationCreate,
    EntityType.SELECTOR: SelectorCreate,
}


def _trimmed_span(*, surface_text: str, start_offset: int | None, end_offset: int | None) -> dict:
    """An analyst-highlighted span without the whitespace swept up at either edge."""
    stripped = surface_text.strip()
    if start_offset is None or end_offset is None or end_offset - start_offset != len(surface_text):
        return {"surface_text": stripped}
    start_offset += len(surface_text) - len(surface_text.lstrip())
    return {"surface_text": stripped, "start_offset": start_offset, "end_offset": start_offset + len(stripped)}


@router.get("", summary="List mentions", response_model=PaginatedMentionsResponse)
async def list_mentions(
    params: Annotated[MentionSearchParameters, Query()], access: DatasetAccessDep, datastore: MentionRepositoryDep
) -> PaginatedMentionsResponse:
    """List mentions in your datasets, filtered by file, dataset, resolution state, or evidence type."""
    return await datastore.list_mentions(access.scoped(params))


@router.post("", summary="Create a mention", response_model=Mention)
async def create_mention(
    mention: MentionCreate,
    access: DatasetAccessDep,
    datastore: MentionDatastoreDep,
    texts: ExtractedTextDatastoreDep,
    files: FileRepositoryDep,
    entities: EntityDatastoreDep,
) -> Mention:
    """Record an analyst-authored mention span, keyed into its name group / selector value.

    A text span belongs to the shared text (every dataset holding it); a copy-level mention to its file's
    dataset. Whitespace at the span's edges is trimmed, and mentions the span overlaps are replaced. A selector
    drawn on an image (a plate) is linked to its selector entity.
    """
    if mention.mentioned_type == MentionedType.EXTRACTED_TEXT:
        text = await texts.get_by_id(mention.mentioned_id)
        if text is None:
            raise EntityNotFoundError("ExtractedText", mention.mentioned_id)
        mention = mention.model_copy(update={"dataset_ids": text.dataset_ids, "file_id": None})
    elif mention.file_id is not None:
        file = await files.get_file_by_id(file_id=mention.file_id)
        if file is None:
            raise EntityNotFoundError("File", mention.file_id)
        mention = mention.model_copy(update={"dataset_ids": [file.dataset_id]})
    access.require_any(mention.dataset_ids)
    is_selector = mention.selector_type is not None or mention.entity_type == EntityType.SELECTOR
    mention = mention.model_copy(
        update=_trimmed_span(
            surface_text=mention.surface_text, start_offset=mention.start_offset, end_offset=mention.end_offset
        )
    )
    mention = mention.model_copy(
        update={
            "normalized_value": mention.normalized_value
            or normalized_value_for(surface_text=mention.surface_text, selector_type=mention.selector_type),
            "entity_attribute": mention.entity_attribute or ("value" if is_selector else "name"),
            "extractor": mention.extractor or MANUAL_EXTRACTOR,
        }
    )
    added = await datastore.add_mention(mention, reviewed_by=access.user.id)
    return await _link_image_selector(added, mentions=datastore, entities=entities)


async def _link_image_selector(
    mention: Mention, *, mentions: MentionDatastoreDep, entities: EntityDatastoreDep
) -> Mention:
    """An analyst's selector on an image (a plate they drew, read or confirmed) points at its selector entity.

    A model's suggestion stays unresolved until then; a value the selector check refuses stays unresolved too.
    """
    if mention.mentioned_type != MentionedType.IMAGE or mention.selector_type is None or len(mention.dataset_ids) != 1:
        return mention
    value, attributes = normalize_selector(mention.selector_type, mention.surface_text)
    if value is None:
        return mention
    entity, _ = await entities.get_or_create_selector(
        dataset_ids=mention.dataset_ids,
        selector_type=mention.selector_type,
        raw_value=mention.surface_text,
        normalized_value=value,
        display_name=value,
        attributes=attributes or None,
    )
    if entity.id == mention.entity_id:
        return mention
    return await mentions.update_mention(mention.id, MentionUpdate(entity_id=entity.id)) or mention


@router.get(
    "/unresolved-names",
    summary="Review queue, grouped by name",
    response_model=PaginatedResolveQueueResponse,
)
async def list_unresolved_names(
    datastore: MentionRepositoryDep,
    dataset_ids: DatasetIdsQueryDep,
    matches: EntityMatchRepositoryDep,
    entities: EntityDatastoreDep,
    access: DatasetAccessDep,
    q: Annotated[str | None, Query(description="Filter by name substring")] = None,
    has_resolution: Annotated[
        bool | None,
        Query(alias="hasResolution", description="Only names with (true) / without (false) a pending resolution"),
    ] = None,
    entity_id: Annotated[
        str | None, Query(alias="entityId", description="Only names with a pending resolution to this entity")
    ] = None,
    exclude_source_tags: Annotated[
        list[str] | None,
        Query(alias="excludeSourceTags", description="Count only mentions in files carrying none of these source tags"),
    ] = None,
    ambiguous: Annotated[
        bool, Query(description="List the name groups marked ambiguous instead (left out of the queue otherwise)")
    ] = False,
    min_mentions: Annotated[
        int, Query(alias="minMentions", ge=1, description="Only name groups with at least this many mentions")
    ] = 1,
    sources: Annotated[
        list[MentionSource] | None, Query(description="Only names with a mention found by any of these sources")
    ] = None,
    sort_by: Annotated[
        EntitySortField,
        Query(alias="sortBy", description="evidence (default), fileCount, mentionCount, or displayName (by name)"),
    ] = EntitySortField.EVIDENCE,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    page: Annotated[int, Query(ge=1)] = 1,
) -> PaginatedResolveQueueResponse:
    """The Resolve queue: distinct unresolved names, each with its pending resolutions.

    One row per name group (not per mention), so "Greg Wexley" seen in 900 emails is a
    single item -- per dataset, since resolution runs per dataset. `resolutions` are the entities the resolver proposes the name is, best
    first -- accept or reject them, or create a new entity. `suggestedType` is a
    heuristic guess only. `elsewhere` lists entities with the same full name that are only in other
    datasets you can see: possibly the same, for a person to merge, never resolved automatically.
    """
    result = await datastore.unresolved_name_group_page(
        dataset_ids=dataset_ids,
        query=q,
        has_resolution=has_resolution,
        entity_id=entity_id,
        exclude_source_tags=exclude_source_tags,
        ambiguous=ambiguous,
        min_mentions=min_mentions,
        extractors=[str(source) for source in sources] if sources else None,
        sort_by=sort_by,
        limit=limit,
        page=page,
    )
    names_by_dataset: dict[str, list[str]] = defaultdict(list)
    for group in result.data:
        names_by_dataset[group.dataset_id].append(group.normalized_value)
    resolutions = {
        dataset_id: await matches.pending_resolutions(dataset_id=dataset_id, names=names)
        for dataset_id, names in names_by_dataset.items()
    }
    readable = access.scope(None)
    elsewhere = {
        dataset_id: await entities.same_name_elsewhere(dataset_id=dataset_id, names=names, readable=readable)
        for dataset_id, names in names_by_dataset.items()
    }
    return PaginatedResolveQueueResponse(
        total=result.total,
        page=result.page,
        limit=result.limit,
        data=[
            NameGroupInQueue(
                **group.model_dump(exclude={"suggested_type"}),
                suggested_type=guess_actor_type(group.surface),
                resolutions=resolutions[group.dataset_id].get(group.normalized_value, [])[:3],
                elsewhere=elsewhere[group.dataset_id].get(group.normalized_value, []),
            )
            for group in result.data
        ],
    )


@router.post("/unresolved-names/ambiguous", summary="Mark a name group ambiguous, or reopen it")
async def set_unresolved_name_ambiguous(
    body: NameGroupAmbiguityRequest, user: CurrentUserDep, datastore: MentionDatastoreDep
) -> dict:
    """An ambiguous name (`Wexley`: two people) leaves the Resolve queue unresolved, keeping its suggestions.

    Its mentions can still be linked one at a time where the text makes it clear.
    """
    found = await datastore.set_name_group_ambiguous(
        dataset_id=body.dataset_id,
        normalized_value=body.normalized_value,
        is_ambiguous=body.is_ambiguous,
        reviewed_by=user.id,
    )
    if not found:
        raise EntityNotFoundError("Name group", body.normalized_value)
    return {"isAmbiguous": body.is_ambiguous}


@router.get(
    "/unresolved-names/files",
    summary="Files of one unresolved name, for deciding per file",
    response_model=PaginatedNameGroupFilesResponse,
)
async def list_name_group_files(
    mentions: MentionDatastoreDep,
    access: DatasetAccessDep,
    dataset_id: Annotated[str, Query(alias="datasetId")],
    normalized_value: Annotated[str, Query(alias="normalizedValue")],
    unclaimed: Annotated[
        bool, Query(description="Leave out files naming exactly one full name (decided per person instead)")
    ] = False,
    named_entity_id: Annotated[
        str | None,
        Query(alias="namedEntityId", description="Only the files where this person is the one named in full"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    page: Annotated[int, Query(ge=1)] = 1,
) -> PaginatedNameGroupFilesResponse:
    """Each file holding the name's unresolved mentions, with the full names in it the name could stand for."""
    access.require(dataset_id)
    return await mentions.name_group_files(
        dataset_id=dataset_id,
        normalized_value=normalized_value,
        unclaimed=unclaimed,
        named_entity_id=named_entity_id,
        limit=limit,
        page=page,
    )


@router.get(
    "/unresolved-names/named-people",
    summary="People named in full in one unresolved name's files",
    response_model=list[NamedPersonFiles],
)
async def list_name_group_named_people(
    mentions: MentionDatastoreDep,
    access: DatasetAccessDep,
    dataset_id: Annotated[str, Query(alias="datasetId")],
    normalized_value: Annotated[str, Query(alias="normalizedValue")],
) -> list[NamedPersonFiles]:
    """Each person named in full alongside the name, with the files where they are the only such person."""
    access.require(dataset_id)
    return await mentions.name_group_named_people(dataset_id=dataset_id, normalized_value=normalized_value)


async def _require_actor(*, entities: EntityDatastoreDep, entity_id: str | None) -> None:
    """A name never resolves to a selector: `Ann Lee` is the person who owns an address, not the address."""
    if entity_id is None:
        return
    entity = await entities.get_entity(entity_id)
    if entity is None:
        raise EntityNotFoundError("Entity", entity_id)
    if entity.entity_type == EntityType.SELECTOR:
        raise ValidationError("entityId", "a name can't be resolved to a selector; pick a person or organization")


@router.post(
    "/resolve-names",
    summary="Resolve a whole name group",
    response_model=ResolveNameGroupResult,
)
async def resolve_name_group(
    body: ResolveNameGroupRequest,
    mentions: MentionDatastoreDep,
    entities: EntityDatastoreDep,
    graph: GraphDatastoreDep,
    access: DatasetAccessDep,
) -> ResolveNameGroupResult:
    """Attach every unresolved `name` mention of one value to an entity, then link header selectors.

    Either `entity_id` (attach to an existing person/organization) or a new
    entity of `entity_type` is used. After attaching, `has_selector` edges are
    (re)built so the actor is linked to the addresses it appeared next to.
    """
    access.require(body.dataset_id)
    await _require_actor(entities=entities, entity_id=body.entity_id)
    entity_id = body.entity_id
    if entity_id is None:
        created = await entities.create_entity(
            EntityCreate(
                dataset_ids=[body.dataset_id],
                entity_type=body.entity_type,
                display_name=(body.display_name or body.normalized_value).strip()[:200],
                source=EntitySource.EXTRACTION,
            )
        )
        entity_id = created.id

    attached = await mentions.attach_names(
        dataset_id=body.dataset_id,
        normalized_value=body.normalized_value,
        entity_id=entity_id,
        file_ids=body.file_ids,
    )
    edges = await graph.link_header_selectors(body.dataset_id, entity_ids=[entity_id])
    return ResolveNameGroupResult(entity_id=entity_id, mentions_attached=attached, has_selector_edges=edges)


@router.post("/dismiss-names", summary="Discard a name group")
async def dismiss_name_group(
    body: DismissNameGroupRequest, access: DatasetAccessDep, mentions: MentionDatastoreDep
) -> dict:
    """Delete every unresolved `name` mention of one value (in `fileIds`, if given) -- 'this isn't an entity'."""
    access.require(body.dataset_id)
    deleted = await mentions.delete_names(
        dataset_id=body.dataset_id, normalized_value=body.normalized_value, file_ids=body.file_ids
    )
    return {"deleted": deleted}


@router.post("/rename-names", summary="Cut a whole name group down to its name", response_model=RenameNameGroupResult)
async def rename_name_group(
    body: RenameNameGroupRequest, user: CurrentUserDep, access: DatasetAccessDep, mentions: MentionDatastoreDep
) -> RenameNameGroupResult:
    """Fix a span the extractor got wrong everywhere at once: `Greg Wexley - Hilltop Boys` -> `Greg Wexley`.

    `name` must be part of the group's name; mentions that don't contain it are left as they are.
    """
    access.require(body.dataset_id)
    renamed_to = normalize_name(body.name)
    if not renamed_to or renamed_to == body.normalized_value or renamed_to not in body.normalized_value:
        raise ValidationError("name", "must be a shorter part of the name group's name")
    renamed, skipped = await mentions.rename_names(
        dataset_id=body.dataset_id, normalized_value=body.normalized_value, name=body.name, reviewed_by=user.id
    )
    if not renamed and not skipped:
        raise EntityNotFoundError("Name group", body.normalized_value)
    return RenameNameGroupResult(normalized_value=renamed_to, renamed=renamed, skipped=skipped)


@router.post(
    "/resolve-names/batch",
    summary="Resolve several name groups at once",
    response_model=ResolveNameGroupsResult,
)
async def resolve_name_groups(
    body: ResolveNameGroupsRequest,
    mentions: MentionDatastoreDep,
    entities: EntityDatastoreDep,
    graph: GraphDatastoreDep,
    access: DatasetAccessDep,
) -> ResolveNameGroupsResult:
    """Attach each name group to `entity_id`, or to a new entity of `entity_type` of its own; relink header selectors once per dataset."""
    for dataset_id in {g.dataset_id for g in body.groups}:
        access.require(dataset_id)
    await _require_actor(entities=entities, entity_id=body.entity_id)
    entity_ids, attached = [], 0
    for group in body.groups:
        entity_id = body.entity_id
        if entity_id is None:
            created = await entities.create_entity(
                EntityCreate(
                    dataset_ids=[group.dataset_id],
                    entity_type=body.entity_type,
                    display_name=(group.display_name or group.normalized_value).strip()[:200],
                    source=EntitySource.EXTRACTION,
                )
            )
            entity_id = created.id
        attached += await mentions.attach_names(
            dataset_id=group.dataset_id, normalized_value=group.normalized_value, entity_id=entity_id
        )
        entity_ids.append(entity_id)
    for dataset_id in {g.dataset_id for g in body.groups}:
        resolved = [eid for g, eid in zip(body.groups, entity_ids, strict=True) if g.dataset_id == dataset_id]
        await graph.link_header_selectors(dataset_id, entity_ids=resolved)
    return ResolveNameGroupsResult(entity_ids=entity_ids, mentions_attached=attached)


@router.post("/dismiss-names/batch", summary="Discard several name groups")
async def dismiss_name_groups(
    body: DismissNameGroupsRequest, access: DatasetAccessDep, mentions: MentionDatastoreDep
) -> dict:
    """Delete every unresolved `name` mention of each group -- 'these aren't entities'."""
    for dataset_id in {g.dataset_id for g in body.groups}:
        access.require(dataset_id)
    deleted = 0
    for group in body.groups:
        deleted += await mentions.delete_names(dataset_id=group.dataset_id, normalized_value=group.normalized_value)
    return {"deleted": deleted}


@router.get("/{mention_id}", summary="Get a mention", response_model=Mention)
async def get_mention(mention: MentionDep) -> Mention:
    """Fetch a single mention."""
    return mention


@router.get(
    "/{mention_id}/resolution",
    summary="Why this mention did or didn't resolve",
    response_model=MentionResolution,
)
async def get_mention_resolution(
    mention_id: str, mention: MentionDep, access: DatasetAccessDep, matches: EntityMatchRepositoryDep
) -> MentionResolution:
    """The scored candidates + per-feature explanation for a mention's name group.

    Covers the negative case too: an empty `candidates` list means nothing blocked,
    or nothing cleared the review floor.
    """
    candidates: list[EntityMatchRef] = []
    resolved_by = None
    # Name groups (and their candidates) are per dataset: read the first of the mention's datasets you can see.
    dataset_id = next(iter(access.accessible(mention.dataset_ids)), None)
    if mention.normalized_value and dataset_id:
        rows = await matches.list_for_name_group(dataset_id=dataset_id, normalized_value=mention.normalized_value)
        candidates = [
            EntityMatchRef(
                id=r.id,
                entity_id=r.entity_id,
                status=r.status,
                similarity_score=r.similarity_score,
                match_method=r.match_method,
                explanation=r.explanation,
            )
            for r in rows
        ]
        confirmed = next((r for r in rows if r.status == "confirmed"), None)
        if confirmed is not None:
            band = confirmed.explanation.band if confirmed.explanation else None
            resolved_by = "system" if band == "auto" and confirmed.reviewed_by is None else "analyst"

    return MentionResolution(
        mention_id=mention_id,
        normalized_value=mention.normalized_value,
        resolved_entity_id=mention.entity_id,
        resolved_by=resolved_by,
        candidates=candidates,
    )


@router.patch("/{mention_id}", summary="Update a mention", response_model=Mention)
async def update_mention(
    mention_id: str,
    current: MentionDep,
    data: MentionUpdate,
    datastore: MentionDatastoreDep,
    entities: EntityDatastoreDep,
    user: CurrentUserDep,
) -> Mention:
    """Relabel or correct a mention (predicted type, span, box, surface text, or resolved entity).

    Sending an image selector's text (a plate read, corrected or confirmed) links it to its selector entity.

    A new `surface_text` is trimmed and re-keys the mention into the matching name group unless
    `normalized_value` is sent. A changed span or type makes the mention analyst-authored.
    """
    if data.surface_text is not None:
        trimmed = _trimmed_span(
            surface_text=data.surface_text, start_offset=data.start_offset, end_offset=data.end_offset
        )
        for field, value in trimmed.items():
            setattr(data, field, value)
    if data.surface_text is not None and "normalized_value" not in data.model_fields_set:
        data.normalized_value = normalized_value_for(
            surface_text=data.surface_text, selector_type=data.selector_type or current.selector_type
        )
    mention = await datastore.update_mention(mention_id, data, reviewed_by=user.id)
    if mention is None:
        raise EntityNotFoundError("Mention", mention_id)
    if "surface_text" not in data.model_fields_set:
        return mention
    return await _link_image_selector(mention, mentions=datastore, entities=entities)


@router.delete("/{mention_id}", summary="Delete a mention", dependencies=[MentionDep])
async def delete_mention(mention_id: str, datastore: MentionDatastoreDep, user: CurrentUserDep) -> dict:
    """Delete a mention span."""
    deleted = await datastore.delete_mention(mention_id, reviewed_by=user.id)
    if not deleted:
        raise EntityNotFoundError("Mention", mention_id)
    return {"deleted": True}


@router.post(
    "/{mention_id}/resolve",
    summary="Resolve a mention",
    response_model=Mention,
    dependencies=[MentionDep],
)
async def resolve_mention(
    mention_id: str,
    body: MentionResolve,
    mentions: MentionDatastoreDep,
    entities: EntityDatastoreDep,
    user: CurrentUserDep,
) -> Mention:
    """Attach an unresolved mention to an existing entity, or create a new entity and attach it."""
    entity_id = body.entity_id
    if entity_id is None:
        if not body.new_entity:
            raise EntityNotFoundError("Entity", "one of entity_id / new_entity is required")
        new_entity = EntityCreate.model_validate(body.new_entity)
        detail = None
        detail_model = _DETAIL_CREATE_MODEL.get(new_entity.entity_type)
        if body.new_entity_detail and detail_model is not None:
            detail_payload = {**body.new_entity_detail, "datasetIds": new_entity.dataset_ids}
            # Location detail is bridged by shared id, not an entity_id FK.
            if new_entity.entity_type != EntityType.LOCATION:
                detail_payload["entityId"] = ""
            detail = detail_model.model_validate(detail_payload)
        created = await entities.create_entity(new_entity, detail=detail, source=TagSource.user(user.id))
        entity_id = created.id

    await mentions.attach_to_entity(mention_id, entity_id)
    resolved = await mentions.get_mention(mention_id)
    if resolved is None:
        raise EntityNotFoundError("Mention", mention_id)
    return resolved
