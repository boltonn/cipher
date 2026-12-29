from datetime import datetime

from pydantic import Field

from cipher.schemas._base.base import BaseModel
from cipher.schemas._base.common import PhoneNumber


class ContactBase(BaseModel):
    """Base contact schema."""

    address: str | None = Field(None, description="Address of the contact")
    date_of_birth: datetime | None = Field(None, description="Date of birth")
    emails: list[str] = Field(default_factory=list, description="Email addresses")
    first_name: str | None = Field(None, description="First name")
    full_name: str | None = Field(None, description="Full name")
    last_name: str | None = Field(None, description="Last name")
    note: str | None = Field(None, description="Additional notes")
    organization: str | None = Field(None, description="Organization")
    phone_numbers: list[PhoneNumber] = Field(default_factory=list, description="Phone numbers")
    date_created: datetime | None = Field(None, description="Creation timestamp")


class ContactCreate(ContactBase):
    """Contact creation schema."""

    file_id: str | None = None


class ContactUpdate(BaseModel):
    """Contact update schema."""

    address: str | None = None
    date_of_birth: datetime | None = None
    emails: list[str] | None = None
    first_name: str | None = None
    full_name: str | None = None
    last_name: str | None = None
    note: str | None = None
    organization: str | None = None
    phone_numbers: list[PhoneNumber] | None = None
    file_id: str | None = None


class Contact(ContactBase):
    """Contact model for API responses."""

    id: str = Field(description="Unique identifier")
    file_id: str | None = None

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "5c07e9d2-4f1b-4a86-b3e8-60d9f2a7c715",
                "file_id": "5d20c8f7-6b14-4a39-8e7c-2f0a1b9d6e83",
                "first_name": "Greg",
                "last_name": "Wexley",
                "full_name": "Greg Wexley",
                "emails": ["gwexley04@corvane.example"],
                "phone_numbers": [{"value": "2165550142", "type": "rawPhoneNumber", "label": "mobile"}],
                "organization": "Corvane Freight",
                "address": None,
                "date_of_birth": None,
                "note": "Call before 9",
                "date_created": "2026-05-14T09:06:12Z",
            }
        },
    }
