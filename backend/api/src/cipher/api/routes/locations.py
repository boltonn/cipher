"""The geospatial surface: query located points, routes and areas for the map viewer.

The map shows observed locations: EXIF GPS, lat/longs written in text, geocoded
addresses, device fixes, cell towers. Gazetteer places (the city/country behind a
resolved place name) keep a `location` row as their entity's detail but are not drawn.
"""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Response

from cipher.api.deps.datastores import EntityRepositoryDep, LocationRepositoryDep
from cipher.api.deps.postgres import LocationDatastoreDep
from cipher.api.utils import stored_country
from cipher.datastores.base.entity import EntityRepository
from cipher.schemas._base.exceptions import EntityNotFoundError
from cipher.schemas.graph.location import Country, Location, LocationQuery, LocationSelector, LocationUpdate
from cipher.schemas.graph.ontology import LocationSource

router = APIRouter(prefix="/locations", tags=["locations"])


# What a map feature carries; dumped by alias, so keys and enum values go out camelCase.
_FEATURE_PROPERTIES = {
    "id",
    "name",
    "category",
    "source",
    "date_recorded",
    "duration_seconds",
    "bearing",
    "velocity",
    "altitude",
    "latitude",
    "longitude",
    "file_id",
    "dataset_id",
    "parent_id",
    "sequence",
    "selector_type",
    "selector_value",
}


async def entity_selectors(entity_id: str, *, entities: EntityRepository) -> list[LocationSelector]:
    """The selectors an entity `has_selector`-owns, as location selector keys (none: matches no location)."""
    return [
        LocationSelector(selector_type=owned.selector_type, selector_value=owned.normalized_value)
        for owned in await entities.owned_selectors([entity_id])
    ]


def _parse_bbox(raw: str | None) -> tuple[float, float, float, float] | None:
    if not raw:
        return None
    parts = raw.split(",")
    try:
        west, south, east, north = (float(p) for p in parts)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="bbox must be 'west,south,east,north'") from exc
    return west, south, east, north


@router.get("", summary="Query locations as GeoJSON")
async def query_locations(
    datastore: LocationRepositoryDep,
    entities: EntityRepositoryDep,
    bbox: Annotated[str | None, Query(description="west,south,east,north in degrees")] = None,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
    sources: Annotated[list[LocationSource] | None, Query()] = None,
    categories: Annotated[list[str] | None, Query()] = None,
    date_from: Annotated[datetime | None, Query(alias="dateFrom")] = None,
    date_to: Annotated[datetime | None, Query(alias="dateTo")] = None,
    parent_id: Annotated[
        str | None, Query(alias="parentId", description="A location's parts in sequence; unset = top-level only")
    ] = None,
    entity_id: Annotated[
        str | None, Query(alias="entityId", description="Only locations seen for this entity's selectors")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=10000)] = 2000,
    page: Annotated[int, Query(ge=1)] = 1,
) -> dict[str, Any]:
    """Return matching locations (points, routes, areas) as a GeoJSON FeatureCollection for the map."""
    query = LocationQuery(
        bbox=_parse_bbox(bbox),
        dataset_ids=dataset_ids or [],
        sources=sources or [],
        categories=categories or [],
        date_from=date_from,
        date_to=date_to,
        parent_id=parent_id,
        selectors=await entity_selectors(entity_id, entities=entities) if entity_id else None,
        limit=limit,
        page=page,
    )
    locations = await datastore.query_locations(query)
    image_ids = await datastore.image_ids_for_files([loc.file_id for loc in locations if loc.file_id])
    features = [
        {
            "type": "Feature",
            "geometry": loc.geo_json.model_dump(mode="json") if loc.geo_json else None,
            "properties": {
                **loc.model_dump(mode="json", by_alias=True, include=_FEATURE_PROPERTIES),
                "imageId": image_ids.get(loc.file_id) if loc.file_id else None,
            },
        }
        for loc in locations
        if loc.geo_json is not None
    ]
    return {"type": "FeatureCollection", "features": features}


@router.get("/categories", summary="Get the distinct categories present among locations", response_model=list[str])
async def get_location_categories(datastore: LocationRepositoryDep) -> list[str]:
    """Distinct location categories, most common first."""
    return await datastore.get_categories()


@router.get("/countries", summary="Every country, by name", response_model=list[Country])
async def list_countries() -> list[Country]:
    """The country picker's options: alpha-2 code (what is stored), alpha-3 and name, from the offline gazetteer."""
    from cipher.places import countries

    return [Country(code=p.country_code, code3=p.country_code3, name=p.name) for p in countries() if p.country_code]


@router.get("/{location_id}", summary="Get a location", response_model=Location)
async def get_location(location_id: str, datastore: LocationRepositoryDep) -> Location:
    """Fetch a single location row."""
    location = await datastore.get_location(location_id)
    if location is None:
        raise EntityNotFoundError("Location", location_id)
    return location


@router.patch("/{location_id}", summary="Update a location", response_model=Location)
async def update_location(location_id: str, data: LocationUpdate, datastore: LocationDatastoreDep) -> Location:
    """Patch a location's name, category, address, country or coordinates."""
    if "country" in data.model_fields_set:
        data = data.model_copy(update={"country": stored_country(data.country)})
    location = await datastore.update_location(location_id, data)
    if location is None:
        raise EntityNotFoundError("Location", location_id)
    return location


@router.delete("/{location_id}", summary="Delete a location", status_code=204)
async def delete_location(location_id: str, datastore: LocationDatastoreDep) -> Response:
    """Delete a location row."""
    if not await datastore.delete_location(location_id):
        raise EntityNotFoundError("Location", location_id)
    return Response(status_code=204)
