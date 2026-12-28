"""Whole-dataset graph: stored `cipher graph-analytics` results (docs/entities.md §4)."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from cipher.api.deps.access import DatasetAccess, DatasetAccessDep, DatasetIdQueryDep
from cipher.api.deps.authentication import CurrentUserDep
from cipher.api.deps.datastores import EntityRepositoryDep, GraphRepositoryDep
from cipher.api.deps.postgres import EnrichmentRunRepositoryDep, GraphAnalyticsRepositoryDep, GroupRepositoryDep
from cipher.schemas._base.exceptions import EntityAlreadyExistsError, EntityNotFoundError
from cipher.schemas.graph.analytics import (
    GRAPH_ANALYTICS_RUN,
    GraphOverview,
    GraphOverviewParameters,
    GraphProjection,
)
from cipher.schemas.graph.entity_relationship import (
    EntityRelationship,
    PaginatedRelationshipEvidence,
    PaginatedRelationshipRows,
    RelationshipEvidenceParameters,
    RelationshipTableSearch,
    RelationshipUpdate,
)
from cipher.schemas.graph.ontology import validate_relationship

router = APIRouter(prefix="/graph", tags=["graph"])


@router.get(
    "/overview",
    summary="Communities, positions and metrics of a dataset's whole graph",
    response_model=GraphOverview,
    response_model_by_alias=True,
)
async def graph_overview(
    dataset_id: DatasetIdQueryDep,
    datastore: GraphAnalyticsRepositoryDep,
    run_datastore: EnrichmentRunRepositoryDep,
    projection: GraphProjection = GraphProjection.COMMUNICATION,
    community: int | None = None,
    include_peripheral: Annotated[bool, Query(alias="includePeripheral")] = False,
    min_weight: Annotated[float, Query(alias="minWeight")] = 1.0,
) -> GraphOverview:
    """Communities and the links between them; `community` adds that community's members and edges.

    Empty `communities` with no `dateComputed` means `cipher graph-analytics` hasn't run on this dataset yet.
    """
    run = await run_datastore.latest_run(dataset_id=dataset_id, enrichment_type=GRAPH_ANALYTICS_RUN, status="completed")
    overview = await datastore.overview(
        GraphOverviewParameters(
            dataset_id=dataset_id,
            projection=projection,
            community=community,
            include_peripheral=include_peripheral,
            min_weight=min_weight,
        ),
        summary=((run.progress or {}).get("overview") if run else None),
    )
    overview.date_computed = run.date_completed if run else None
    if overview.date_computed:
        overview.changes_since = await datastore.changes_since(dataset_id=dataset_id, since=overview.date_computed)
    pending = await run_datastore.pending_run(dataset_id=dataset_id, enrichment_type=GRAPH_ANALYTICS_RUN)
    overview.pending_run_status = pending.status if pending else None
    return overview


@router.post(
    "/relationships/search",
    summary="Stored relationships as table rows (dataset-wide or touching some entities)",
    response_model=PaginatedRelationshipRows,
    response_model_by_alias=True,
)
async def search_relationships(
    request: RelationshipTableSearch, access: DatasetAccessDep, graph: GraphRepositoryDep
) -> PaginatedRelationshipRows:
    """Both ends named, sortable by weight / most recent / type, filterable by type and either end's name."""
    access.require(request.dataset_id)
    return await graph.search_relationship_rows(request)


@router.get(
    "/relationships/evidence",
    summary="The files, photos and decisions behind one relationship",
    response_model=PaginatedRelationshipEvidence,
    response_model_by_alias=True,
)
async def relationship_evidence(
    params: Annotated[RelationshipEvidenceParameters, Query()], graph: GraphRepositoryDep
) -> PaginatedRelationshipEvidence:
    """Newest first. Ends are as drawn: a person stands for the addresses they own on communication edges.

    Row-level security limits the evidence to datasets the user can see.
    """
    return await graph.relationship_evidence(params)


async def _editable_relationship(relationship_id: str, access: DatasetAccess, graph) -> EntityRelationship:  # noqa: ANN001
    relationship = await graph.get_relationship(relationship_id)
    if relationship is None:
        raise EntityNotFoundError("Relationship", relationship_id)
    access.require_any(relationship.dataset_ids)
    return relationship


@router.patch(
    "/relationships/{relationship_id}",
    summary="Change a relationship's type or weight",
    response_model=EntityRelationship,
    response_model_by_alias=True,
)
async def update_relationship(
    relationship_id: str,
    update: RelationshipUpdate,
    user: CurrentUserDep,
    access: DatasetAccessDep,
    graph: GraphRepositoryDep,
    entities: EntityRepositoryDep,
    groups: GroupRepositoryDep,
) -> EntityRelationship:
    """A new type must be allowed between the two ends (ontology, group kind); the edge becomes the analyst's."""
    relationship = await _editable_relationship(relationship_id, access, graph)
    if update.relationship_type and update.relationship_type != relationship.relationship_type:
        src = await entities.get_entity(relationship.src_entity_id)
        dst = await entities.get_entity(relationship.dst_entity_id)
        if src is None or dst is None:
            raise EntityNotFoundError("Entity", relationship.dst_entity_id if src else relationship.src_entity_id)
        try:
            validate_relationship(
                relationship_type=update.relationship_type, src_type=src.entity_type, dst_type=dst.entity_type
            )
            await groups.check_member(relationship_type=update.relationship_type, member=src, group=dst)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        return await graph.update_relationship(relationship_id, update, reviewed_by=user.id)
    except EntityAlreadyExistsError as exc:
        raise HTTPException(status_code=409, detail="These two already have a relationship of that type") from exc


@router.delete("/relationships/{relationship_id}", summary="Delete a relationship", status_code=204)
async def delete_relationship(relationship_id: str, access: DatasetAccessDep, graph: GraphRepositoryDep) -> None:
    """Removes the stored edge; extraction may add it again if the evidence is still there."""
    await _editable_relationship(relationship_id, access, graph)
    await graph.delete_relationship_by_id(relationship_id)
