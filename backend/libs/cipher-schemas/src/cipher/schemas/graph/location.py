"""A located thing from any source: a point, a route (LineString) or an area (Polygon).

A `Location` is standalone: it may reference a source `file` (a photo's EXIF GPS),
be the resolved detail of a knowledge-graph entity (`entity.location_id` points at
it), both, or neither. When a location *is* an entity it shares the entity's id.

`geo_json` is the shape; `latitude`/`longitude` are always derived from it (a point
on its surface) for sorting and tables. A location can be made of child locations
(a route's waypoints, the areas along it): children point at it with `parent_id`
and are ordered by `sequence`, since their points may carry no time.

`selector_type`/`selector_value` say whose observation this is (the phone a cell
tower saw, the device a photo came from) without putting it in the graph: it shows
up for a person once that selector is linked to them.
"""

from datetime import datetime
from typing import Any

from geojson_pydantic.geometries import Geometry
from pydantic import Field

from cipher.schemas._base.base import BaseModel
from cipher.schemas._base.common import PaginatedResponse
from cipher.schemas.graph.ontology import LocationSource, SelectorType

_DATASET_IDS = "Every dataset this belongs to: an observation's file's, a place's entity's"


class LocationBase(BaseModel):
    """Base location schema."""

    file_id: str | None = Field(default=None, description="Source file this point was extracted from")

    latitude: float | None = Field(
        default=None,
        ge=-90,
        le=90,
        description="Latitude in decimal degrees (WGS 84); none for an address not on a map",
    )
    longitude: float | None = Field(default=None, ge=-180, le=180, description="Longitude in decimal degrees (WGS 84)")
    altitude: float | None = Field(default=None, description="Metres above sea level")
    geo_json: Geometry | None = Field(
        default=None,
        description="The shape (Point, LineString, Polygon, ...); latitude/longitude are derived from it when set",
    )
    geohash: str | None = Field(default=None, max_length=12, description="Geohash of lat/lon, for coarse matching")
    precision_m: float | None = Field(default=None, ge=0, description="Approximate positional uncertainty in metres")

    bearing: int | None = Field(default=None, ge=0, le=359, description="Heading in degrees: 0 north, clockwise")
    pitch: float | None = Field(default=None, ge=-90, le=90, description="Tilt in degrees: 0 level, 90 up, -90 down")
    velocity: float | None = Field(default=None, ge=0, description="Speed over ground, m/s")
    velocity_accuracy: float | None = Field(default=None, ge=0, description="1-sigma uncertainty of velocity, m/s")
    horizontal_accuracy: float | None = Field(default=None, ge=0, description="1-sigma horizontal uncertainty, metres")
    vertical_accuracy: float | None = Field(default=None, ge=0, description="1-sigma altitude uncertainty, metres")

    name: str | None = Field(default=None, description="Human-readable place or facility name")
    category: str | None = Field(default=None, description="Semantic kind, e.g. 'home', 'camera', 'park'")
    address: str | None = Field(default=None, description="Free-text address or place description")
    city: str | None = Field(default=None, description="City, from the gazetteer or the source")
    admin_area: str | None = Field(default=None, description="State/province/region")
    country: str | None = Field(default=None, description="Country")
    tags: list[str] = Field(
        default_factory=list,
        description="Mirror of the location entity's tags (set them on the entity -- they carry provenance there)",
    )
    attributes: dict[str, Any] = Field(default_factory=dict, description="Source key/values (provenance, counts)")

    source: LocationSource = Field(
        default=LocationSource.NAME_MENTION, description="Where the coordinates/address came from"
    )
    source_id: str | None = Field(default=None, description="The provider's own identifier for this place")
    date_recorded: datetime | None = Field(
        default=None, description="When this point was observed (photo capture time, GPS ping time, call start)"
    )
    duration_seconds: float | None = Field(
        default=None, ge=0, description="How long the observation lasted from `date_recorded` (a call, a stay)"
    )

    parent_id: str | None = Field(default=None, description="The location this one is part of (a route's waypoint)")
    sequence: int | None = Field(default=None, ge=0, description="Order among the parent's children, from 0")
    selector_type: SelectorType | None = Field(default=None, description="Type of the selector that was observed here")
    selector_value: str | None = Field(
        default=None, description="The selector, normalized like `selector.normalized_value` (E.164 phone, IMEI, ...)"
    )


class LocationPart(LocationBase):
    """A part of a location (a route's waypoint, an area); it takes its parent's provenance and datasets."""

    children: list["LocationPart"] = Field(
        default_factory=list, description="Parts of this location in order (a route's waypoints or areas)"
    )


class LocationCreate(LocationPart):
    """Location creation schema; `children` are written with it, in order (their `sequence` is their index)."""

    dataset_ids: list[str] = Field(min_length=1, description=_DATASET_IDS)


class LocationUpdate(BaseModel):
    """Location update schema."""

    latitude: float | None = Field(default=None, ge=-90, le=90, description="Latitude in decimal degrees (WGS 84)")
    longitude: float | None = Field(default=None, ge=-180, le=180, description="Longitude in decimal degrees (WGS 84)")
    altitude: float | None = Field(default=None)
    geo_json: Geometry | None = Field(default=None, description="New shape; replaces latitude/longitude")
    geohash: str | None = Field(default=None, max_length=12)
    precision_m: float | None = Field(default=None, ge=0)
    bearing: int | None = Field(default=None, ge=0, le=359)
    pitch: float | None = Field(default=None, ge=-90, le=90)
    velocity: float | None = Field(default=None, ge=0)
    velocity_accuracy: float | None = Field(default=None, ge=0)
    horizontal_accuracy: float | None = Field(default=None, ge=0)
    vertical_accuracy: float | None = Field(default=None, ge=0)
    name: str | None = Field(default=None)
    category: str | None = Field(default=None)
    address: str | None = Field(default=None)
    city: str | None = Field(default=None, description="City, from the gazetteer or the source")
    admin_area: str | None = Field(default=None)
    country: str | None = Field(default=None, description="Country")
    attributes: dict[str, Any] | None = Field(default=None)
    source: LocationSource | None = Field(default=None)
    source_id: str | None = Field(default=None)
    date_recorded: datetime | None = Field(default=None)
    duration_seconds: float | None = Field(default=None, ge=0)
    selector_type: SelectorType | None = Field(default=None)
    selector_value: str | None = Field(default=None)


class Location(LocationBase):
    """Location model for API responses."""

    id: str = Field(description="Unique identifier")
    dataset_ids: list[str] = Field(description=_DATASET_IDS)
    date_created: datetime = Field(description="When the record was created")
    date_updated: datetime = Field(description="When the record was last changed")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "82d5b0f6-3e9c-4c71-a8b4-6f17e2c09da5",
                "dataset_ids": ["6f1d2c34-8a5b-4e07-9c21-3b7f5a9e0d12"],
                "file_id": "5d20c8f7-6b14-4a39-8e7c-2f0a1b9d6e83",
                "latitude": 41.5021,
                "longitude": -81.6954,
                "altitude": 183.4,
                "geo_json": None,
                "geohash": None,
                "precision_m": None,
                "bearing": 212,
                "pitch": None,
                "velocity": 0.0,
                "velocity_accuracy": None,
                "horizontal_accuracy": 4.7,
                "vertical_accuracy": None,
                "name": None,
                "category": None,
                "address": None,
                "city": None,
                "admin_area": None,
                "country": None,
                "tags": ["depot"],
                "attributes": {},
                "source": "exif",
                "source_id": None,
                "date_recorded": "2026-05-14T09:06:12Z",
                "duration_seconds": None,
                "parent_id": None,
                "sequence": None,
                "selector_type": None,
                "selector_value": None,
                "date_created": "2026-05-15T08:30:00Z",
                "date_updated": "2026-05-16T14:05:00Z",
            },
        },
    }


class Country(BaseModel):
    """A country as the app offers it: stored as `code`, shown by `name`."""

    code: str = Field(description="ISO 3166-1 alpha-2, the form every country field stores")
    code3: str | None = Field(default=None, description="ISO 3166-1 alpha-3")
    name: str


class LocationSelector(BaseModel):
    """A selector to match against a location's `selector_type` + `selector_value`."""

    selector_type: SelectorType
    selector_value: str


class LocationQuery(BaseModel):
    """Filter surface for the map viewer."""

    bbox: tuple[float, float, float, float] | None = Field(
        default=None, description="(west, south, east, north) in degrees"
    )
    dataset_ids: list[str] = Field(default_factory=list)
    sources: list[LocationSource] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    date_from: datetime | None = Field(default=None, description="Keep points with date_recorded at or after this")
    date_to: datetime | None = Field(default=None, description="Keep points with date_recorded at or before this")
    parent_id: str | None = Field(
        default=None, description="A location's children, in sequence; unset = top-level locations only"
    )
    selectors: list[LocationSelector] | None = Field(
        default=None, description="Keep locations observed for one of these selectors; an empty list matches none"
    )
    limit: int = Field(default=2_000, ge=1, le=10_000)
    page: int = Field(default=1, ge=1)


class PaginatedLocationsResponse(PaginatedResponse):
    """Paginated response for locations (table view)."""

    data: list[Location] = Field(description="List of locations")
