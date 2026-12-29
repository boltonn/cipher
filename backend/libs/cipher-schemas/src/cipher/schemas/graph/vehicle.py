"""Type-specific detail for an `entity` of type vehicle (1:1 with `entity`)."""

from datetime import datetime

from pydantic import Field

from cipher.schemas._base.base import BaseModel


class VehicleUpdate(BaseModel):
    """Vehicle detail fields; the plate is a `license_plate` selector the vehicle `has_selector`."""

    make: str | None = Field(default=None, description="Manufacturer, e.g. Toyota")
    model: str | None = Field(default=None, description="Model, e.g. Hilux")
    year: int | None = Field(default=None, ge=1880, le=2100, description="Model year")
    color: str | None = Field(default=None, description="Colour as written, e.g. white")
    body_type: str | None = Field(default=None, description="car, truck, van, motorbike, bus, boat, aircraft, ...")
    vin: str | None = Field(default=None, max_length=17, description="Vehicle identification number")


class Vehicle(VehicleUpdate):
    """Vehicle detail model for API responses."""

    entity_id: str = Field(description="The entity node this detail belongs to")
    date_created: datetime = Field(description="When the record was created")
    date_updated: datetime = Field(description="When the record was last changed")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "entity_id": "2f95c7a0-61be-4d83-9c4e-b8a03d17f652",
                "make": "Ford",
                "model": "Transit",
                "year": 2021,
                "color": "white",
                "body_type": "van",
                "vin": None,
                "date_created": "2026-05-15T08:30:00Z",
                "date_updated": "2026-05-15T08:30:00Z",
            }
        },
    }
