"""Organization pages: hierarchy, people and suggestions of one organization (an `entity` of type organization).

The hierarchy is each organization's one `sub_org_of` edge; ids are entity ids.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from cipher.api.deps.access import DatasetAccessDep
from cipher.api.deps.authentication import CurrentUserDep
from cipher.api.deps.datastores import EntityRepositoryDep, NameSuggestionRepositoryDep
from cipher.api.deps.postgres import EntityDatastoreDep
from cipher.datastores.base.entity import EntityRepository
from cipher.schemas._base.exceptions import EntityNotFoundError
from cipher.schemas.graph.ontology import EntityType
from cipher.schemas.graph.organization import (
    MovePeopleRequest,
    MovePeopleResult,
    NameSuggestion,
    OrganizationPeopleParameters,
    OrganizationStructure,
    OrganizationSuggestion,
    OrganizationTree,
    PaginatedOrganizationPeople,
    SubUnitSkipped,
    SubUnitsRequest,
    SubUnitsResult,
)

router = APIRouter(prefix="/organizations", tags=["organizations"])


_ScopeDatasetIds = Annotated[
    list[str] | None, Query(alias="datasetIds", description="Only units and edges in these datasets")
]


@router.get(
    "/{organization_id}/structure",
    summary="An organization's hierarchy, locations and people",
    response_model=OrganizationStructure,
)
async def get_organization_structure(organization_id: str, datastore: EntityRepositoryDep) -> OrganizationStructure:
    """Parent chain (`sub_org_of` upward), sub-organizations, `located_in` locations and `employed_by`/`member_of` people."""
    entity = await datastore.get_entity(organization_id)
    if entity is None:
        raise EntityNotFoundError("Entity", organization_id)
    if entity.entity_type != EntityType.ORGANIZATION:
        raise HTTPException(status_code=400, detail="Only organizations have a structure")
    return await datastore.organization_structure(organization_id)


@router.post(
    "/{organization_id}/sub-units",
    summary="Put organizations under this one",
    response_model=SubUnitsResult,
)
async def add_sub_units(
    organization_id: str, request: SubUnitsRequest, user: CurrentUserDep, entities: EntityDatastoreDep
) -> SubUnitsResult:
    """Make each organization in `unitIds` a unit of this one.

    Each gets one `sub_org_of` edge, replacing an earlier parent. One that can't (not an organization, this one
    itself, or this one already sits below it) is skipped with the reason.
    """
    await _require_organization(organization_id, entities)
    skipped: list[SubUnitSkipped] = []
    for unit_id in dict.fromkeys(request.unit_ids):
        try:
            await entities.set_organization_parent(unit_id, organization_id, reviewed_by=user.id)
            await entities.settle_parent_suggestions(unit_id, organization_id, reviewed_by=user.id)
        except ValueError as exc:
            skipped.append(SubUnitSkipped(entity_id=unit_id, reason=str(exc)))
    return SubUnitsResult(moved=len(dict.fromkeys(request.unit_ids)) - len(skipped), skipped=skipped)


@router.post(
    "/{organization_id}/people/move",
    summary="Move people's employment or membership links to this organization",
    response_model=MovePeopleResult,
)
async def move_people(
    organization_id: str, request: MovePeopleRequest, user: CurrentUserDep, entities: EntityDatastoreDep
) -> MovePeopleResult:
    """Point each link in `relationshipIds` at this organization, which must be in the same chart.

    A link that can't move (another chart, not employment or membership) is skipped with the reason.
    """
    await _require_organization(organization_id, entities)
    return await entities.move_people(request.relationship_ids, organization_id=organization_id, reviewed_by=user.id)


@router.delete("/{organization_id}/parent", summary="Take an organization out from under its parent", status_code=204)
async def remove_parent(organization_id: str, user: CurrentUserDep, entities: EntityDatastoreDep) -> None:
    """Delete the organization's `sub_org_of` edge: it becomes top level, and its pending parents are rejected."""
    try:
        await entities.set_organization_parent(organization_id, None)
        await entities.settle_parent_suggestions(organization_id, None, reviewed_by=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/{organization_id}/suggestions",
    summary="Pending people suggested for an organization unit",
    response_model=list[OrganizationSuggestion],
)
async def list_organization_suggestions(
    organization_id: str, access: DatasetAccessDep, datastore: EntityRepositoryDep, dataset_ids: _ScopeDatasetIds = None
) -> list[OrganizationSuggestion]:
    """Person<->unit candidates awaiting review on this unit or below; resolve via /relationship-candidates."""
    await _require_organization(organization_id, datastore)
    return await datastore.organization_suggestions(organization_id, dataset_ids=access.scope(dataset_ids))


@router.get(
    "/{organization_id}/name-suggestions",
    summary="Signature relationships on this unit whose names are not settled yet",
    response_model=list[NameSuggestion],
)
async def list_organization_name_suggestions(
    organization_id: str,
    access: DatasetAccessDep,
    datastore: EntityRepositoryDep,
    names: NameSuggestionRepositoryDep,
    dataset_ids: _ScopeDatasetIds = None,
) -> list[NameSuggestion]:
    """Per name pair: what each name resolved to, the resolver's guess, or who owns the sending address."""
    await _require_organization(organization_id, datastore)
    scope = access.scope(dataset_ids)
    tree = await datastore.organization_tree(organization_id, dataset_ids=scope)
    return await names.list_suggestions(unit_ids={n.entity.id for n in tree.nodes}, dataset_ids=scope)


async def _require_organization(organization_id: str, datastore: EntityRepository) -> None:
    entity = await datastore.get_entity(organization_id)
    if entity is None:
        raise EntityNotFoundError("Entity", organization_id)
    if entity.entity_type != EntityType.ORGANIZATION:
        raise HTTPException(status_code=400, detail="Only organizations have a structure")


@router.get(
    "/{organization_id}/tree",
    summary="The whole organization hierarchy this unit belongs to",
    response_model=OrganizationTree,
)
async def get_organization_tree(
    organization_id: str, access: DatasetAccessDep, datastore: EntityRepositoryDep, dataset_ids: _ScopeDatasetIds = None
) -> OrganizationTree:
    """Every unit from the top-most `sub_org_of` ancestor down, parent-linked, with per-unit people counts.

    With `datasetIds`, only units in those datasets (and the units above them) and edges found there.
    """
    await _require_organization(organization_id, datastore)
    return await datastore.organization_tree(organization_id, dataset_ids=access.scope(dataset_ids))


@router.get(
    "/{organization_id}/people",
    summary="People within or connected to an organization unit",
    response_model=PaginatedOrganizationPeople,
)
async def list_organization_people(
    organization_id: str,
    params: Annotated[OrganizationPeopleParameters, Query()],
    access: DatasetAccessDep,
    datastore: EntityRepositoryDep,
) -> PaginatedOrganizationPeople:
    """One row per person<->unit edge; members are `employed_by`/`member_of`, anything else is connected."""
    await _require_organization(organization_id, datastore)
    scoped = params.model_copy(update={"dataset_ids": access.scope(params.dataset_ids)})
    return await datastore.organization_people(organization_id, scoped)
