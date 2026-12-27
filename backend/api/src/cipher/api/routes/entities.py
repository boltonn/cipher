import asyncio
from functools import cache
from typing import Annotated

import phonenumbers
from fastapi import APIRouter, HTTPException, Query
from loguru import logger
from pyselectors.normalize import normalize_selector
from sqlalchemy.exc import IntegrityError

from cipher.api.deps.access import DatasetAccessDep, match_discoverable
from cipher.api.deps.authentication import CurrentUserDep
from cipher.api.deps.connections import DatastoresDep
from cipher.api.deps.datastores import (
    EntityMatchRepositoryDep,
    EntityRepositoryDep,
    LocationRepositoryDep,
    MentionRelationshipRepositoryDep,
    MentionRepositoryDep,
    NameSuggestionRepositoryDep,
    RelationshipCandidateRepositoryDep,
)
from cipher.api.deps.postgres import (
    CommentDatastoreDep,
    EntityDatastoreDep,
    EntityMatchDatastoreDep,
    GraphDatastoreDep,
    GroupDatastoreDep,
    MentionDatastoreDep,
    MentionRelationshipDatastoreDep,
    NameSuggestionDatastoreDep,
    RelationshipCandidateDatastoreDep,
)
from cipher.api.routes.locations import entity_selectors
from cipher.api.utils import stored_country
from cipher.datastores.postgres.utils import normalize_name
from cipher.orchestration.ambiguous_names import take_apart
from cipher.orchestration.resolve_entities import suggest_merges_for_entity
from cipher.orchestration.resolve_locations import place_entities
from cipher.places import Gazetteer
from cipher.schemas._base.base import camelize_keys
from cipher.schemas._base.exceptions import EntityNotFoundError
from cipher.schemas._base.review import ReviewStatus
from cipher.schemas.graph.entity import (
    Entity,
    EntityAttachRequest,
    EntityAttachResult,
    EntityAttributeValues,
    EntityBatchRequest,
    EntityBreakdown,
    EntityCreate,
    EntityMergeRequest,
    EntityProfile,
    EntityRetypeRequest,
    EntitySearchParameters,
    EntitySearchResult,
    EntitySummary,
    EntityUpdate,
    PaginatedEntitiesResponse,
    PaginatedLinkedSelectorsResponse,
    PaginatedRelatedEntitiesResponse,
    RelatedEntitySearchParameters,
    RelatedEntitySort,
    RestrictedEvidence,
    SelectorMention,
    UnresolveNameRequest,
)
from cipher.schemas.graph.entity_match import (
    DecisionSource,
    EntityMatch,
    EntityMatchBatchReview,
    EntityMatchReview,
    EntityMatchSearchParameters,
    NameGroupDismissRequest,
    PaginatedEntityMatchesResponse,
    PaginatedEntityMatchGroupsResponse,
)
from cipher.schemas.graph.entity_relationship import (
    EntityRelationship,
    EntityRelationshipCreate,
    GraphResponse,
    PaginatedRelationshipCandidatesResponse,
    PaginatedRelationshipsResponse,
    RelationshipCandidateMethod,
    RelationshipCandidateSearchParameters,
    RelationshipReview,
    RelationshipSearchParameters,
    TopConnectionsRequest,
    TopConnectionsResponse,
    TraversalDirection,
)
from cipher.schemas.graph.entity_resolution import ResolutionExplanation
from cipher.schemas.graph.group import (
    ChatGroupCreate,
    EmailGroupCreate,
    GroupCreate,
    GroupCreated,
    group_kind_label,
    group_kinds_reference,
    with_article,
)
from cipher.schemas.graph.location import LocationQuery, LocationUpdate, PaginatedLocationsResponse
from cipher.schemas.graph.mention import (
    MentionedType,
    MentionProvenance,
    MentionSearchParameters,
    PaginatedEntitySourceFilesResponse,
    PaginatedMentionsResponse,
    ResolvedName,
)
from cipher.schemas.graph.mention_relationship import RelationshipEvidence
from cipher.schemas.graph.ontology import (
    EntityType,
    Ontology,
    RelationshipSource,
    RelationshipType,
    SelectorType,
    build_ontology,
    validate_relationship,
)
from cipher.schemas.graph.organization import (
    NameSuggestion,
    NameSuggestionAccept,
    NameSuggestionAccepted,
    NameSuggestionDismiss,
    OrganizationUpdate,
)
from cipher.schemas.graph.selector import SelectorEvidence, SelectorLinkRequest, SelectorRegion, SelectorUpdate
from cipher.schemas.graph.vehicle import VehicleUpdate
from cipher.schemas.identity.person import merge_choices
from cipher.schemas.ingestion.dataset import DiscoverableMatches
from cipher.schemas.interaction.comment import CommentableType
from cipher.schemas.interaction.tag import TagSource

router = APIRouter(prefix="/entities", tags=["entities"])


def _normalize_selector_value(
    selector_type: SelectorType, raw: str, region_hint: str | None
) -> tuple[str | None, dict[str, str]]:
    """Canonicalize + validate a manually entered selector via the extraction pipeline.

    Returns ``(normalized_value | None, attributes)``; a None value means the
    input failed validation for its type (bad phone, IBAN checksum, ...).
    """
    if not raw.strip():
        return None, {}
    return normalize_selector(selector_type, raw, region_hint)


@router.post("", summary="Create an entity node", response_model=Entity)
async def create_entity(
    entity: EntityCreate, user: CurrentUserDep, access: DatasetAccessDep, datastore: EntityDatastoreDep
) -> Entity:
    """Manually create an entity node in a dataset or deck you're a member of; its tags are yours."""
    access.require(*entity.dataset_ids)
    return await datastore.create_entity(entity, source=TagSource.user(user.id))


@router.post("/attach", summary="Add entities to a dataset or deck", response_model=EntityAttachResult)
async def attach_entities(
    request: EntityAttachRequest, access: DatasetAccessDep, datastore: EntityDatastoreDep
) -> EntityAttachResult:
    """Add these entities to a dataset or deck you're a member of: its members can then see them."""
    access.require(request.dataset_id)
    attached = await datastore.attach_to_dataset(entity_ids=request.entity_ids, dataset_id=request.dataset_id)
    return EntityAttachResult(attached=attached)


@router.delete("/{entity_id}/datasets/{dataset_id}", summary="Take an entity off a dataset or deck", status_code=204)
async def detach_entity(
    entity_id: str, dataset_id: str, access: DatasetAccessDep, datastore: EntityDatastoreDep
) -> None:
    """Remove a dataset or deck you're a member of from an entity, unless it has mentions there."""
    access.require(dataset_id)
    if not await datastore.detach_from_dataset(entity_id, dataset_id=dataset_id):
        raise HTTPException(
            status_code=409, detail="It has mentions in that dataset. Unresolve them first, then remove it."
        )


@router.post("/groups", summary="Create a group", response_model=GroupCreated)
async def create_group(
    request: GroupCreate,
    user: CurrentUserDep,
    access: DatasetAccessDep,
    groups: GroupDatastoreDep,
    entities: EntityDatastoreDep,
) -> GroupCreated:
    """A `group` entity of any kind (default `analyst_set`); members are the `memberIds` its kind takes.

    An email group's `address` becomes its own selector and its key; a chat group's key is its `chatId`.
    """
    access.require(request.dataset_id)
    selector_id, key, platform = None, None, None
    if isinstance(request, EmailGroupCreate):
        normalized, attributes = _normalize_selector_value(SelectorType.EMAIL, request.address, None)
        if not normalized:
            raise HTTPException(status_code=422, detail=f"'{request.address}' is not a valid email address")
        selector, _ = await entities.get_or_create_selector(
            dataset_ids=[request.dataset_id],
            selector_type=SelectorType.EMAIL,
            raw_value=request.address.strip(),
            normalized_value=normalized,
            attributes=attributes or None,
        )
        selector_id, key, platform = selector.id, normalized, "email"
    elif isinstance(request, ChatGroupCreate):
        key, platform = request.chat_id, request.platform
    try:
        entity, member_count = await groups.create_group(
            request, reviewed_by=user.id, key=key, platform=platform, selector_id=selector_id
        )
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"{with_article(group_kind_label(request.kind)).capitalize()} with that identifier already exists",
        ) from exc
    return GroupCreated(entity=entity, member_count=member_count)


@router.get("", summary="List/filter entities", response_model=PaginatedEntitiesResponse)
async def list_entities(
    params: Annotated[EntitySearchParameters, Query()], datastore: EntityRepositoryDep
) -> PaginatedEntitiesResponse:
    """List entity nodes with fuzzy name match, type/tag/selector filters, and pagination."""
    return await datastore.list_entities(params)


@router.get(
    "/discoverable",
    summary="Discoverable datasets you can't open with entities matching this name search (names only)",
    response_model=DiscoverableMatches,
    response_model_by_alias=True,
)
async def list_entities_discoverable(
    params: Annotated[EntitySearchParameters, Query()],
    access: DatasetAccessDep,
    stores: DatastoresDep,
    datastore: EntityRepositoryDep,
) -> DiscoverableMatches:
    """Only for a name search (`query`): without one, every dataset with any entity would match."""
    if not (params.query or "").strip():
        return DiscoverableMatches()

    async def probe(dataset_id: str) -> bool:
        one = params.model_copy(update={"dataset_ids": [dataset_id], "page": 1, "limit": 1})
        return bool((await datastore.list_entities(one)).data)

    return await match_discoverable(access=access, stores=stores, repositories=(datastore,), probe=probe)


@router.get(
    "/search",
    summary="Resolve a name or selector to entities",
    response_model=list[EntitySearchResult],
)
async def search_entities(
    datastore: EntityRepositoryDep,
    dataset_ids: Annotated[list[str], Query(alias="datasetIds", min_length=1, description="Datasets to search within")],
    q: Annotated[str | None, Query(description="Name/alias to fuzzy-match")] = None,
    selector: Annotated[str | None, Query(description="Normalized selector value for exact match")] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 5,
    exclude_selectors: Annotated[
        bool, Query(alias="excludeSelectors", description="Name matches only among people, organizations, ...")
    ] = False,
) -> list[EntitySearchResult]:
    """Fast entity resolution: exact selector lookup and/or trigram name match, best score per entity."""
    best: dict[str, EntitySearchResult] = {}
    for dataset_id in dict.fromkeys(dataset_ids):
        found: list[EntitySearchResult] = []
        if selector:
            hit = await datastore.search_by_selector(dataset_id=dataset_id, normalized_value=selector)
            if hit:
                found.append(
                    EntitySearchResult(
                        **EntitySummary.model_validate(hit.model_dump()).model_dump(),
                        match_reason="exact selector",
                        score=1.0,
                    )
                )
        if q:
            found.extend(
                await datastore.search_by_name(
                    dataset_id=dataset_id, query=q, limit=limit, exclude_selectors=exclude_selectors
                )
            )
        for result in found:
            if result.id not in best or result.score > best[result.id].score:
                best[result.id] = result
    return sorted(best.values(), key=lambda result: result.score, reverse=True)[:limit]


@router.get("/ontology", summary="Entity-layer registry (types, relationships, roles)", response_model=Ontology)
async def get_ontology() -> Ontology:
    """The relationship types, endpoint constraints, role vocabularies and group kinds the connection UI is built from."""
    return build_ontology().model_copy(update={"group_kinds": group_kinds_reference()})


@router.get(
    "/breakdown",
    summary="Entity / selector counts for a dataset",
    response_model=EntityBreakdown,
)
async def get_entity_breakdown(
    datastore: EntityRepositoryDep,
    dataset_ids: Annotated[
        list[str] | None, Query(alias="datasetIds", description="Scope to these datasets; omit for all")
    ] = None,
) -> EntityBreakdown:
    """Counts by entity type, selector type, and selector subtype -- feeds the dataset-view chart."""
    return await datastore.entity_breakdown(dataset_ids=dataset_ids)


@router.get(
    "/selector-regions",
    summary="Phone regions valid for selector normalization",
    response_model=list[SelectorRegion],
)
async def list_selector_regions() -> list[SelectorRegion]:
    """ISO-3166-1 alpha-2 regions the phone normalizer accepts, each with its calling code.

    This is the exact set `region_hint` may take, so the frontend picker can't offer a
    value the backend would reject.
    """
    return sorted(
        (
            SelectorRegion(code=r, calling_code=phonenumbers.country_code_for_region(r))
            for r in phonenumbers.SUPPORTED_REGIONS
        ),
        key=lambda region: region.code,
    )


@router.get("/matches", summary="Entity resolution review queue", response_model=PaginatedEntityMatchesResponse)
async def list_entity_matches(
    params: Annotated[EntityMatchSearchParameters, Query()], datastore: EntityMatchRepositoryDep
) -> PaginatedEntityMatchesResponse:
    """List candidate mention-to-entity resolutions awaiting review."""
    return await datastore.list_matches(params)


@router.get(
    "/matches/groups",
    summary="Grouped resolution review queue",
    response_model=PaginatedEntityMatchGroupsResponse,
)
async def list_entity_match_groups(
    params: Annotated[EntityMatchSearchParameters, Query()], datastore: EntityMatchRepositoryDep
) -> PaginatedEntityMatchGroupsResponse:
    """One card per name group -- top candidate + alternatives -- for fast bulk triage."""
    return await datastore.list_match_groups(params)


@router.post("/matches/{match_id}/resolve", summary="Resolve an entity match", response_model_by_alias=True)
async def resolve_entity_match(
    match_id: str, review: EntityMatchReview, user: CurrentUserDep, datastore: EntityMatchDatastoreDep
):
    """Confirm or reject a candidate resolution."""
    resolved = await datastore.resolve_match(match_id, review.model_copy(update={"reviewed_by": user.id}))
    if resolved is None:
        raise EntityNotFoundError("EntityMatch", match_id)
    return resolved


@router.post("/matches/resolve-batch", summary="Bulk-resolve entity matches")
async def resolve_entity_matches_batch(
    body: EntityMatchBatchReview, user: CurrentUserDep, datastore: EntityMatchDatastoreDep
) -> dict:
    """Apply many confirm/reject decisions in one transaction -- the fast bulk-annotation path."""
    return camelize_keys(await datastore.resolve_matches_batch(reviewed_by=user.id, decisions=body.decisions))


@router.post("/matches/name-group/dismiss", summary="Dismiss a name group ('none of these')")
async def dismiss_entity_match_name_group(
    body: NameGroupDismissRequest, user: CurrentUserDep, datastore: EntityMatchDatastoreDep
) -> dict:
    """Reject every pending candidate for a name group -- a captured negative for calibration."""
    rejected = await datastore.dismiss_name_group(
        dataset_id=body.dataset_id,
        normalized_value=body.normalized_value,
        reviewed_by=user.id,
        review_note=body.review_note,
    )
    return {"rejected": rejected}


@router.get(
    "/relationship-candidates",
    summary="Relationship review queue",
    response_model=PaginatedRelationshipCandidatesResponse,
)
async def list_relationship_candidates(
    params: Annotated[RelationshipCandidateSearchParameters, Query()],
    datastore: RelationshipCandidateRepositoryDep,
) -> PaginatedRelationshipCandidatesResponse:
    """List proposed edges awaiting review."""
    return await datastore.list_candidates(params)


@router.get(
    "/relationship-candidates/{candidate_id}/evidence",
    summary="Source passages behind a proposed edge",
    response_model=list[RelationshipEvidence],
)
async def list_relationship_candidate_evidence(
    candidate_id: str,
    access: DatasetAccessDep,
    datastore: RelationshipCandidateRepositoryDep,
    relations: MentionRelationshipRepositoryDep,
) -> list[RelationshipEvidence]:
    """Each extractor sighting of the two entities together (e.g. every signature), with a text snippet."""
    candidate = await datastore.get_by_id(candidate_id)
    if candidate is None:
        raise EntityNotFoundError("RelationshipCandidate", candidate_id)
    if candidate.method == RelationshipCandidateMethod.EMAIL_DOMAIN:
        addresses = (candidate.explanation or {}).get("addresses", [])
        return await relations.emails_from(addresses, dataset_ids=access.scope(None))
    return await relations.evidence_for(
        src_entity_id=candidate.src_entity_id,
        dst_entity_id=candidate.dst_entity_id,
        relationship_type=candidate.relationship_type,
        dataset_ids=access.scope(None),
    )


@router.get(
    "/name-suggestions/unplaced",
    summary="Signature employers that are not an organization yet",
    response_model=list[NameSuggestion],
)
async def list_unplaced_name_suggestions(
    access: DatasetAccessDep, names: NameSuggestionRepositoryDep
) -> list[NameSuggestion]:
    """People whose signatures name an organization with no entity and no resolver guess."""
    return await names.list_suggestions(dataset_ids=access.scope(None))


@router.get(
    "/name-suggestions/evidence",
    summary="Source passages behind a name-level suggestion",
    response_model=list[RelationshipEvidence],
)
async def list_name_suggestion_evidence(
    ids: Annotated[list[str], Query(alias="ids")], access: DatasetAccessDep, relations: MentionRelationshipRepositoryDep
) -> list[RelationshipEvidence]:
    """Each signature behind it, both names marked."""
    return await relations.evidence_for(mention_relationship_ids=ids, dataset_ids=access.scope(None))


@router.post(
    "/name-suggestions/accept",
    summary="Accept a name-level suggestion",
    response_model=NameSuggestionAccepted,
)
async def accept_name_suggestion(
    body: NameSuggestionAccept, user: CurrentUserDep, access: DatasetAccessDep, names: NameSuggestionDatastoreDep
) -> NameSuggestionAccepted:
    """Settle both names (attach the name group; create the entity if no id is given; confirm it) and add the edge."""
    access.require(body.dataset_id)
    try:
        return await names.accept(body, reviewed_by=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/name-suggestions/dismiss", summary="Dismiss a name-level suggestion")
async def dismiss_name_suggestion(
    body: NameSuggestionDismiss, user: CurrentUserDep, names: NameSuggestionDatastoreDep
) -> dict:
    """Never offer it again; the names stay in the Resolve queue."""
    return camelize_keys({"dismissed": await names.dismiss(body.mention_relationship_ids, reviewed_by=user.id)})


@router.post(
    "/relationship-candidates/{candidate_id}/resolve",
    summary="Resolve a relationship candidate",
    response_model_by_alias=True,
)
async def resolve_relationship_candidate(
    candidate_id: str, review: RelationshipReview, user: CurrentUserDep, datastore: RelationshipCandidateDatastoreDep
):
    """Confirm (promote to a real edge) or reject a proposed edge."""
    resolved = await datastore.resolve(candidate_id, review.model_copy(update={"reviewed_by": user.id}))
    if resolved is None:
        raise EntityNotFoundError("RelationshipCandidate", candidate_id)
    return resolved


@router.get(
    "/{entity_id}/attributes",
    summary="Every value the data gives an entity's attributes, and conflicts",
    response_model=list[EntityAttributeValues],
)
async def get_entity_attributes(entity_id: str, datastore: EntityDatastoreDep) -> list[EntityAttributeValues]:
    """Date of birth, sex, nationality, place of birth...: each value with its files ("also seen")."""
    return await datastore.attribute_values(entity_id)


@router.get("/{entity_id}", summary="Get an entity", response_model=Entity)
async def get_entity(entity_id: str, datastore: EntityRepositoryDep) -> Entity:
    """Fetch a single entity node."""
    entity = await datastore.get_entity(entity_id)
    if entity is None:
        raise EntityNotFoundError("Entity", entity_id)
    return entity


@router.patch("/{entity_id}", summary="Update an entity", response_model=Entity)
async def update_entity(
    entity_id: str, data: EntityUpdate, user: CurrentUserDep, datastore: EntityDatastoreDep
) -> Entity:
    """Patch an entity node; a tag list edit is recorded as yours."""
    entity = await datastore.update_entity(entity_id, data, user_id=user.id)
    if entity is None:
        raise EntityNotFoundError("Entity", entity_id)
    return entity


_DETAIL_UPDATE_MODEL = {
    EntityType.ORGANIZATION: OrganizationUpdate,
    EntityType.LOCATION: LocationUpdate,
    EntityType.SELECTOR: SelectorUpdate,
    EntityType.VEHICLE: VehicleUpdate,
}


@router.patch("/{entity_id}/detail", summary="Update an entity's type-specific detail")
async def update_entity_detail(entity_id: str, body: dict, datastore: EntityDatastoreDep) -> dict:
    """Patch the organization/location/selector/vehicle detail row for an entity.

    Person detail (date of birth, sex, nationality) is edited through the persons API.
    """
    entity = await datastore.get_entity(entity_id)
    if entity is None:
        raise EntityNotFoundError("Entity", entity_id)
    if entity.entity_type == EntityType.PERSON:
        raise HTTPException(
            status_code=400,
            detail=f"Edit person detail via PATCH /persons/{entity.person_id}",
        )
    model = _DETAIL_UPDATE_MODEL.get(entity.entity_type)
    if model is None:
        raise HTTPException(status_code=400, detail=f"No editable detail for {entity.entity_type}")
    try:
        data = model.model_validate(body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(data, OrganizationUpdate | LocationUpdate) and "country" in data.model_fields_set:
        data = data.model_copy(update={"country": stored_country(data.country)})
    try:
        detail = await datastore.update_detail(entity_id, data)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if detail is None:
        raise EntityNotFoundError("Entity detail", entity_id)
    return camelize_keys(detail)


@router.delete("/{entity_id}", summary="Delete an entity")
async def delete_entity(
    entity_id: str,
    datastore: EntityDatastoreDep,
    comment_datastore: CommentDatastoreDep,
    mention_datastore: MentionDatastoreDep,
    discard_mentions: Annotated[
        bool, Query(alias="discardMentions", description="Also delete its mentions ('not an entity')")
    ] = False,
) -> dict:
    """Delete an entity node and its detail/edges (cascade).

    By default mentions pointing at it are unresolved (FK ``SET NULL``) and go
    back to Review; with ``discardMentions`` they are deleted too, so the value
    doesn't return. Relationships and resolution/merge decisions naming it
    cascade-delete. Comments reference it polymorphically (no real FK), so
    they're purged explicitly. An entity a dataset you aren't a member of also
    holds is only taken off your datasets (``detached``), with its edges there.
    """
    if await datastore.get_entity(entity_id) is None:
        raise EntityNotFoundError("Entity", entity_id)
    deleted_mentions = await mention_datastore.delete_by_entity(entity_id) if discard_mentions else 0
    removed = await datastore.delete_entity(entity_id)
    if not removed:
        raise EntityNotFoundError("Entity in your datasets", entity_id)
    deleted_comments = 0
    if removed.deleted:
        deleted_comments = await comment_datastore.delete_by_commentable(
            commentable_type=CommentableType.ENTITY, commentable_id=entity_id
        )
    logger.info(
        f"{'Deleted' if removed.deleted else 'Detached'} entity {entity_id}: "
        f"{deleted_mentions} mentions, {deleted_comments} comments"
    )
    return {"deleted": bool(removed.deleted), "detached": bool(removed.detached), "mentionsDeleted": deleted_mentions}


@router.get("/{entity_id}/profile", summary="Entity dossier", response_model=EntityProfile)
async def get_entity_profile(entity_id: str, access: DatasetAccessDep, datastore: EntityRepositoryDep) -> EntityProfile:
    """Aggregate view: attributes, selectors, mention counts, related entities, linked faces.

    The entity graph is open to everyone; the sample mentions quote file text, so only
    those from your datasets are included.
    """
    profile = await datastore.get_profile(entity_id)
    if profile is None:
        raise EntityNotFoundError("Entity", entity_id)
    return profile.model_copy(
        update={"top_mentions": [m for m in profile.top_mentions if access.accessible(m.dataset_ids)]}
    )


@router.get(
    "/{entity_id}/restricted-evidence",
    summary="Evidence you can't see",
    response_model=list[RestrictedEvidence],
)
async def get_restricted_evidence(
    entity_id: str, access: DatasetAccessDep, datastore: EntityDatastoreDep
) -> list[RestrictedEvidence]:
    """How many mentions, faces and identity documents about the entity sit only in datasets you can't see.

    Counts and the discoverable datasets that would grant them, never the evidence. Admins see everything,
    so they get none.
    """
    readable = access.scope(None)
    if readable is None:
        return []
    return await datastore.restricted_evidence(entity_id, readable=readable)


@router.post("/{entity_id}/promote", summary="Promote a provisional entity", response_model=Entity)
async def promote_entity(entity_id: str, user: CurrentUserDep, datastore: EntityDatastoreDep) -> Entity:
    """Keep a provisional entity as a new canonical one (a person gets its own person page).

    Rejects its pending merge proposals -- the analyst has said it is none of them.
    """
    entity = await datastore.promote_entity(entity_id, reviewed_by=user.id)
    if entity is None:
        raise EntityNotFoundError("Entity", entity_id)
    return entity


@router.post("/promote-batch", summary="Verify many auto-created entities")
async def promote_entities_batch(body: EntityBatchRequest, user: CurrentUserDep, datastore: EntityDatastoreDep) -> dict:
    """Bulk Verify -- keep each auto-created entity as a real one (see `promote`)."""
    promoted = [await datastore.promote_entity(entity_id, reviewed_by=user.id) for entity_id in body.entity_ids]
    return {"promoted": sum(entity is not None for entity in promoted)}


@cache
def _gazetteer():

    return Gazetteer.load()


@router.post("/retype", summary="Change the type of auto-created entities")
async def retype_entities(body: EntityRetypeRequest, datastore: EntityDatastoreDep) -> dict:
    """Person / organization / product / group / location for auto-created entities (e.g. `Maplecrest Towers` minted as a person).

    Their name mentions follow; edges and suggestions the new type can't have are removed, possible
    duplicates of the new type are suggested, and later resolution runs keep the type. One that becomes a
    location the gazetteer knows (`DELAWARE`) is folded into that shared place entity. Verified
    entities are refused -- edit those by hand.
    """
    totals = {"retyped": 0, "mentions": 0, "edges_removed": 0, "places_matched": 0, "merges_suggested": 0}
    entity_ids: list[str] = []
    for entity_id in dict.fromkeys(body.entity_ids):
        entity = await datastore.get_entity(entity_id)
        if entity is None:
            raise EntityNotFoundError("Entity", entity_id)
        try:
            counts = await datastore.retype_entity(entity_id, body.entity_type)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if counts is None:
            raise EntityNotFoundError("Entity", entity_id)
        totals["retyped"] += 1
        totals["mentions"] += counts["mentions"]
        totals["edges_removed"] += counts["edges_removed"]
        totals["merges_suggested"] += await suggest_merges_for_entity(datastore.session, entity_id)
        final_id = entity_id
        if body.entity_type == EntityType.LOCATION:
            gazetteer = await asyncio.to_thread(_gazetteer)
            if place := gazetteer.resolve(entity.display_name):
                place_id = (await place_entities(datastore.session, [place], dataset_ids=entity.dataset_ids))[place.id]
                await datastore.merge_entities(canonical_id=place_id, provisional_id=entity_id)
                totals["places_matched"] += 1
                final_id = place_id
        entity_ids.append(final_id)
    return camelize_keys({**totals, "entity_ids": entity_ids})


@router.post("/{entity_id}/ambiguous", summary="Mark an auto-created entity's name ambiguous")
async def mark_entity_ambiguous(entity_id: str, user: CurrentUserDep, datastore: EntityDatastoreDep) -> dict:
    """Its name could be several entities (`Wexley`: two people), so it is taken apart.

    Its mentions go back to unresolved, its merge suggestions become suggestions for its name, and the name
    leaves the Resolve queue as ambiguous, so a mention can still be linked one at a time where the text
    makes it clear. Only auto-created, unverified entities.
    """
    keys = await take_apart(datastore.session, entity_id=entity_id, reviewed_by=user.id)
    return {"names": keys}


@router.post("/{entity_id}/merge", summary="Merge entities into this one")
async def merge_into_entity(
    entity_id: str, body: EntityMergeRequest, datastore: EntityDatastoreDep, relations: MentionRelationshipDatastoreDep
) -> dict:
    """Fold each source into the path entity: mentions, edges, faces and reviews move, its names become aliases.

    Sources share the target's type; a verified source may be merged too (an analyst picked it), and the
    target stays verified if either was. A person whose date of birth or sex differs answers 409
    `mergeConflict`; resend with `choices`.
    """
    target = await datastore.get_entity(entity_id)
    if target is None:
        raise EntityNotFoundError("Entity", entity_id)
    source_ids = [source_id for source_id in dict.fromkeys(body.source_ids) if source_id != entity_id]
    for source_id in source_ids:
        source = await datastore.get_entity(source_id)
        if source is None:
            raise EntityNotFoundError("Entity", source_id)
        if source.entity_type != target.entity_type:
            raise HTTPException(status_code=422, detail=f"{source.display_name} must be a {target.entity_type}")
    choices = merge_choices(body.choices)
    for source_id in source_ids:
        await datastore.merge_entities(canonical_id=entity_id, provisional_id=source_id, choices=choices)
    # the merged names may finish email-signature links: offer them as suggestions now
    await relations.promote_to_candidates(entity_ids=[entity_id])
    return {"merged": len(source_ids)}


@router.post(
    "/{entity_id}/names/unresolve",
    summary="Unmerge a name group: take its mentions off the entity and back to the Resolve queue",
)
async def unresolve_entity_name(
    entity_id: str, body: UnresolveNameRequest, user: CurrentUserDep, datastore: EntityMatchDatastoreDep
) -> dict:
    """Undo a name-group resolution: its mentions detach and its resolution returns to pending.

    An automatic merge's name is rejected for this entity instead, so it isn't merged back.
    """
    detached = await datastore.unresolve_name_group(
        entity_id=entity_id, normalized_value=body.normalized_value, reviewed_by=user.id
    )
    return {"detached": detached}


@router.get(
    "/{entity_id}/merge-candidates",
    summary="Canonical entities this provisional entity may duplicate",
    response_model=list[EntityMatch],
)
async def get_entity_merge_candidates(entity_id: str, datastore: EntityMatchRepositoryDep) -> list[EntityMatch]:
    """Merge proposals filed against this entity by `dedupe-entities` (empty unless it's a stub)."""
    return await datastore.list_for_provisional(provisional_entity_id=entity_id)


@router.get(
    "/{entity_id}/possible-duplicates",
    summary="Auto-created entities that may be this one",
    response_model=list[EntityMatch],
)
async def get_entity_possible_duplicates(entity_id: str, datastore: EntityMatchRepositoryDep) -> list[EntityMatch]:
    """Pending proposals that an auto-created entity or an unresolved name group is this entity."""
    return await datastore.list_duplicates_of(entity_id=entity_id)


@router.get(
    "/{entity_id}/related",
    summary="Paginated neighbours of an entity",
    response_model=PaginatedRelatedEntitiesResponse,
)
async def list_related_entities(
    entity_id: str,
    datastore: EntityRepositoryDep,
    direction: Annotated[TraversalDirection, Query()] = TraversalDirection.BOTH,
    relationship_type: Annotated[RelationshipType | None, Query()] = None,
    entity_type: Annotated[
        EntityType | None, Query(alias="entityType", description="Only neighbours of this type")
    ] = None,
    exclude_entity_type: Annotated[
        EntityType | None,
        Query(alias="excludeEntityType", description="Leave out neighbours of this type (e.g. selectors)"),
    ] = None,
    sort: Annotated[RelatedEntitySort, Query()] = RelatedEntitySort.WEIGHT,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
    page: Annotated[int, Query(ge=1)] = 1,
) -> PaginatedRelatedEntitiesResponse:
    """Neighbours of an entity with their connecting edge, sortable by edge weight."""
    return await datastore.list_related(
        entity_id,
        RelatedEntitySearchParameters(
            direction=direction.value,
            relationship_type=relationship_type,
            entity_type=entity_type,
            exclude_entity_type=exclude_entity_type,
            sort=sort,
            limit=limit,
            page=page,
        ),
    )


@router.post(
    "/{entity_id}/selectors",
    summary="Attach a selector to an actor entity",
    response_model=SelectorMention,
)
async def attach_selector(
    entity_id: str,
    body: SelectorLinkRequest,
    user: CurrentUserDep,
    datastore: EntityDatastoreDep,
    graph: GraphDatastoreDep,
    mentions: MentionDatastoreDep,
) -> SelectorMention:
    """Link a selector to the entity and report how many mentions already carry its normalized value."""
    actor = await datastore.get_entity(entity_id)
    if actor is None:
        raise EntityNotFoundError("Entity", entity_id)
    try:
        validate_relationship(
            relationship_type=RelationshipType.HAS_SELECTOR,
            src_type=actor.entity_type,
            dst_type=EntityType.SELECTOR,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    normalized, attributes = _normalize_selector_value(body.selector_type, body.raw_value, body.region_hint)
    if not normalized:
        raise HTTPException(status_code=422, detail=f"'{body.raw_value}' is not a valid {body.selector_type} selector")

    if not actor.dataset_ids:
        raise HTTPException(status_code=422, detail="Add the entity to a dataset before linking a selector to it")
    selector, _ = await datastore.get_or_create_selector(
        dataset_ids=actor.dataset_ids,
        selector_type=body.selector_type,
        selector_subtype=body.selector_subtype,
        raw_value=body.raw_value.strip(),
        normalized_value=normalized,
        region_hint=body.region_hint,
        attributes=attributes or None,
    )
    await graph.upsert_relationship(
        EntityRelationshipCreate(
            src_entity_id=entity_id,
            dst_entity_id=selector.id,
            relationship_type=RelationshipType.HAS_SELECTOR,
            source=RelationshipSource.MANUAL,
        ),
        reviewed_by=user.id,
    )
    matching = await mentions.list_mentions(MentionSearchParameters(normalized_value=normalized, limit=1))
    return SelectorMention(
        entity_id=selector.id,
        selector_type=body.selector_type,
        selector_subtype=body.selector_subtype,
        normalized_value=normalized,
        mention_count=matching.total,
    )


@router.get(
    "/{entity_id}/selectors",
    summary="Selectors linked to an entity",
    response_model=PaginatedLinkedSelectorsResponse,
)
async def list_entity_selectors(
    entity_id: str,
    datastore: EntityRepositoryDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
    page: Annotated[int, Query(ge=1)] = 1,
) -> PaginatedLinkedSelectorsResponse:
    """One page of the entity's selectors by name, each with its header (sent / received) and text usage counts."""
    return await datastore.list_selectors(entity_id, page=page, limit=limit)


@router.get(
    "/{entity_id}/locations",
    summary="Locations seen for an entity's selectors",
    response_model=PaginatedLocationsResponse,
)
async def list_entity_locations(
    entity_id: str,
    entities: EntityRepositoryDep,
    locations: LocationRepositoryDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
    page: Annotated[int, Query(ge=1)] = 1,
) -> PaginatedLocationsResponse:
    """One page of the locations observed for the selectors the entity owns (a phone's cell towers), newest first."""
    query = LocationQuery(selectors=await entity_selectors(entity_id, entities=entities), limit=limit, page=page)
    total = await locations.count_locations(query)
    return PaginatedLocationsResponse(
        total=total, page=page, limit=limit, data=await locations.query_locations(query) if total else []
    )


@router.get(
    "/{entity_id}/names",
    summary="Names the evidence uses for an entity",
    response_model=list[ResolvedName],
)
async def entity_names(
    entity_id: str, datastore: EntityRepositoryDep, mentions: MentionRepositoryDep, matches: EntityMatchRepositoryDep
) -> list[ResolvedName]:
    """Resolved name groups, most mentions first: whether each is a curated alias, and the rule if merged automatically."""
    entity = await datastore.get_entity(entity_id)
    if entity is None:
        raise EntityNotFoundError("Entity", entity_id)
    aliases = {normalize_name(a) for a in [*(entity.aliases or []), entity.display_name] if a}
    rules: dict[str, ResolutionExplanation] = {}
    params = EntityMatchSearchParameters(entity_id=entity_id, status=ReviewStatus.CONFIRMED, limit=100)
    while True:
        page = await matches.list_matches(params)
        rules |= {
            m.normalized_value: m.explanation
            for m in page.data
            if m.normalized_value
            and m.decision_source == DecisionSource.SYSTEM_AUTO
            and m.explanation
            and m.explanation.auto_rule
        }
        if params.page * params.limit >= page.total:
            break
        params = params.model_copy(update={"page": params.page + 1})
    return [
        name.model_copy(
            update={
                "is_alias": name.normalized_value in aliases,
                "merge_rule": (why := rules.get(name.normalized_value)) and why.auto_rule,
                "merged_with": why and why.merged_with,
            }
        )
        for name in await mentions.names_for_entity(entity_id)
    ]


@router.get(
    "/{entity_id}/same-phone",
    summary="The same phone number written differently (with or without its country code)",
    response_model=list[Entity],
)
async def same_phone(entity_id: str, datastore: EntityDatastoreDep) -> list[Entity]:
    """Phone selectors whose digits end with this one's (or this one's end with theirs), at least 7 digits."""
    return await datastore.same_phone(entity_id)


@router.get(
    "/{entity_id}/selector-evidence",
    summary="Header usage and current owners of candidate selectors",
    response_model=list[SelectorEvidence],
)
async def selector_evidence(
    entity_id: str, mentions: MentionRepositoryDep, ids: Annotated[list[str], Query()]
) -> list[SelectorEvidence]:
    """The evidence behind a proposed link: how often each address is used, under which names, and who owns it."""
    return await mentions.selector_evidence(ids)


@router.post(
    "/{entity_id}/selectors/{selector_id}",
    summary="Link an existing selector node to an actor entity",
)
async def link_selector(
    entity_id: str, selector_id: str, user: CurrentUserDep, datastore: EntityDatastoreDep, graph: GraphDatastoreDep
) -> dict:
    """Manual `has_selector` edge to this exact selector node (the one its mentions point at).

    Unlike `POST /{entity_id}/selectors`, which creates-or-reuses a dataset-agnostic node
    from a typed value, this links the node the data already uses -- so every email that
    carries it is attributed. Manual edges are never pruned by the inferred-link reconcile.
    """
    actor = await datastore.get_entity(entity_id)
    selector = await datastore.get_entity(selector_id)
    if actor is None:
        raise EntityNotFoundError("Entity", entity_id)
    if selector is None:
        raise EntityNotFoundError("Selector", selector_id)
    try:
        validate_relationship(
            relationship_type=RelationshipType.HAS_SELECTOR,
            src_type=actor.entity_type,
            dst_type=selector.entity_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await graph.upsert_relationship(
        EntityRelationshipCreate(
            src_entity_id=entity_id,
            dst_entity_id=selector_id,
            relationship_type=RelationshipType.HAS_SELECTOR,
            source=RelationshipSource.MANUAL,
        ),
        reviewed_by=user.id,
    )
    return {"linked": True}


@router.delete("/{entity_id}/selectors/{selector_id}", summary="Detach a selector from an entity")
async def detach_selector(entity_id: str, selector_id: str, graph: GraphDatastoreDep) -> dict:
    """Remove the has_selector edge. The selector node and its detail row are left intact."""
    removed = await graph.delete_relationship(
        src_entity_id=entity_id,
        dst_entity_id=selector_id,
        relationship_type=RelationshipType.HAS_SELECTOR,
    )
    if not removed:
        raise EntityNotFoundError("Selector link", selector_id)
    return {"detached": True}


@router.get(
    "/{entity_id}/mentions",
    summary="Mentions of an entity",
    response_model=PaginatedMentionsResponse,
)
async def list_entity_mentions(
    entity_id: str,
    access: DatasetAccessDep,
    datastore: MentionRepositoryDep,
    mentioned_type: Annotated[MentionedType | None, Query()] = None,
    provenance: Annotated[MentionProvenance | None, Query()] = None,
    file_id: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
    page: Annotated[int, Query(ge=1)] = 1,
) -> PaginatedMentionsResponse:
    """List the evidence spans that mention this entity in your datasets, optionally one evidence class."""
    return await datastore.list_mentions(
        access.scoped(
            MentionSearchParameters(
                entity_id=entity_id,
                mentioned_type=mentioned_type,
                provenance=provenance,
                file_id=file_id,
                resolved=True,
                limit=limit,
                page=page,
            )
        )
    )


@router.get(
    "/{entity_id}/sources",
    summary="Files holding evidence for an entity",
    response_model=PaginatedEntitySourceFilesResponse,
)
async def list_entity_sources(
    entity_id: str,
    access: DatasetAccessDep,
    datastore: MentionRepositoryDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
    page: Annotated[int, Query(ge=1)] = 1,
) -> PaginatedEntitySourceFilesResponse:
    """One row per file in your datasets holding any evidence for this entity.

    Whatever found it: a name in text (NER), a pattern match, an email header, an email signature,
    an ID document, a plate, a contact card. Each row says what found it and the first text offset
    to open the file at.
    """
    return await datastore.entity_sources(entity_id, dataset_ids=access.scope(None), page=page, limit=limit)


@router.get(
    "/{entity_id}/relationships",
    summary="Confirmed edges touching an entity",
    response_model=PaginatedRelationshipsResponse,
)
async def list_entity_relationships(
    entity_id: str,
    datastore: GraphDatastoreDep,
    direction: Annotated[TraversalDirection, Query()] = TraversalDirection.BOTH,
    relationship_type: Annotated[RelationshipType | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    page: Annotated[int, Query(ge=1)] = 1,
) -> PaginatedRelationshipsResponse:
    """List depth-1 confirmed edges for an entity."""
    return await datastore.list_relationships(
        RelationshipSearchParameters(
            entity_id=entity_id,
            direction=direction,
            relationship_type=relationship_type,
            limit=limit,
            page=page,
        )
    )


@router.post("/top-connections", summary="Rank strongest connections", response_model=TopConnectionsResponse)
async def top_connections(request: TopConnectionsRequest, datastore: GraphDatastoreDep) -> TopConnectionsResponse:
    """Rank the seeds' neighbours by summed edge weight; seeds may be actors or bare selectors."""
    return await datastore.top_connections(request)


@router.get("/{entity_id}/graph", summary="Bounded graph traversal", response_model=GraphResponse)
async def traverse_entity_graph(
    entity_id: str,
    datastore: GraphDatastoreDep,
    depth: Annotated[int, Query(ge=1, le=3)] = 2,
    direction: Annotated[TraversalDirection, Query()] = TraversalDirection.BOTH,
    types: Annotated[str | None, Query(description="Comma-separated relationship types")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    min_weight: Annotated[
        float, Query(alias="minWeight", ge=0, description="Drop weighted edges below this (keeps unweighted)")
    ] = 0,
    roll_up: Annotated[
        bool, Query(alias="rollUp", description="Consolidate selectors: draw each with a sole owner as that owner")
    ] = False,
    unrolled_ids: Annotated[
        list[str] | None,
        Query(alias="unrolledIds", description="With rollUp: owners whose selectors are still drawn separately"),
    ] = None,
    hide_role_addresses: Annotated[
        bool, Query(alias="hideRoleAddresses", description="Drop unowned noreply@ / info@ style addresses")
    ] = False,
) -> GraphResponse:
    """Return the subgraph reachable from an entity within `depth` hops."""
    relationship_types = None
    if types:
        try:
            relationship_types = [RelationshipType(t.strip()) for t in types.split(",") if t.strip()]
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    graph = await datastore.traverse(
        start_entity_id=entity_id,
        max_depth=depth,
        relationship_types=relationship_types,
        direction=direction,
        limit=limit,
        min_weight=min_weight,
        roll_up=roll_up,
        unrolled_ids=unrolled_ids,
        hide_role_addresses=hide_role_addresses,
    )
    if not graph.nodes:  # the start itself is always a node, unless it doesn't exist
        raise EntityNotFoundError("Entity", entity_id)
    return graph


@router.post(
    "/{entity_id}/relationships",
    summary="Assert an edge from an entity",
    response_model=EntityRelationship,
)
async def create_entity_relationship(
    entity_id: str,
    relationship: EntityRelationshipCreate,
    user: CurrentUserDep,
    datastore: GraphDatastoreDep,
    entities: EntityDatastoreDep,
    groups: GroupDatastoreDep,
) -> EntityRelationship:
    """Manually assert a typed edge; validated against the ontology's endpoint rules and the group's kind."""
    if relationship.src_entity_id != entity_id:
        raise HTTPException(status_code=422, detail="src_entity_id must match the path entity")
    relationship = relationship.model_copy(update={"source": RelationshipSource.MANUAL})
    src = await entities.get_entity(relationship.src_entity_id)
    dst = await entities.get_entity(relationship.dst_entity_id)
    if src is None or dst is None:
        raise EntityNotFoundError("Entity", relationship.dst_entity_id if src else relationship.src_entity_id)
    try:
        validate_relationship(
            relationship_type=relationship.relationship_type,
            src_type=src.entity_type,
            dst_type=dst.entity_type,
            role=relationship.attributes.get("role"),
        )
        await groups.check_member(relationship_type=relationship.relationship_type, member=src, group=dst)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if relationship.relationship_type == RelationshipType.SUB_ORG_OF:
        try:
            await entities.set_organization_parent(entity_id, relationship.dst_entity_id, reviewed_by=user.id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return next(
            r
            for r in (
                await datastore.list_relationships(
                    RelationshipSearchParameters(
                        entity_id=entity_id,
                        direction=TraversalDirection.OUT,
                        relationship_type=RelationshipType.SUB_ORG_OF,
                    )
                )
            ).data
        )

    shared = [d for d in src.dataset_ids if d in dst.dataset_ids]
    if not shared:
        raise HTTPException(status_code=422, detail="Add both entities to a shared dataset before linking them")
    relationship = relationship.model_copy(update={"dataset_ids": shared})
    return await datastore.upsert_relationship(relationship, reviewed_by=user.id)
