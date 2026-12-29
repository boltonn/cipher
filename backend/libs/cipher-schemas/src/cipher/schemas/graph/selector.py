"""Type-specific detail for an `entity` of type selector (1:1 with `entity`).

A selector is a strong typed identifier (phone, email, passport, IMEI, IBAN,
handle, ...). `normalized_value` plus `selector_type` is the blocking key used
during entity resolution and is unique: one selector per identifier, shared by every dataset it is in; `selector_subtype`
(telegram, btc_address, ...) is descriptive and optional.
"""

from datetime import datetime

from pydantic import Field

from cipher.schemas._base.base import BaseModel
from cipher.schemas.graph.ontology import SelectorSubtype, SelectorType


class SelectorBase(BaseModel):
    """Base selector detail schema."""

    entity_id: str = Field(description="The entity node this detail belongs to")
    dataset_ids: list[str] = Field(min_length=1, description="Every dataset it was seen in (its entity's datasets)")
    selector_type: SelectorType
    selector_subtype: SelectorSubtype | None = Field(
        default=None, description="Specific provider/network/scheme, e.g. telegram, btc_address"
    )
    raw_value: str = Field(description="The selector as first seen")
    normalized_value: str = Field(description="Canonical form (E.164 phone, lowercased email, ...)")
    region_hint: str | None = Field(default=None, description="Region used to normalize, e.g. phone country")
    attributes: dict[str, str] = Field(
        default_factory=dict,
        description="Kind-specific facts from validation (iban country/bank, crypto network, phone carrier, ...)",
    )


class SelectorCreate(SelectorBase):
    """Selector detail creation schema."""

    pass


class SelectorUpdate(BaseModel):
    """Selector detail update schema."""

    raw_value: str | None = Field(default=None)
    region_hint: str | None = Field(default=None)
    attributes: dict[str, str] | None = Field(default=None)


class Selector(SelectorBase):
    """Selector detail model for API responses."""

    id: str = Field(description="Unique identifier")
    date_created: datetime = Field(description="When the record was created")
    date_updated: datetime = Field(description="When the record was last changed")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "a4c8e2f1-5b90-4d37-8e16-9f2b7d03c5a8",
                "entity_id": "a4c8e2f1-5b90-4d37-8e16-9f2b7d03c5a8",
                "dataset_ids": ["0b6f2d4e-93a7-4c18-b5d0-6e1f7a28c394"],
                "selector_type": "phone",
                "selector_subtype": None,
                "raw_value": "(216) 555-0142",
                "normalized_value": "2165550142",
                "region_hint": None,
                "attributes": {},
                "date_created": "2026-05-15T08:30:00Z",
                "date_updated": "2026-05-15T08:30:00Z",
            }
        },
    }


class SelectorLinkRequest(BaseModel):
    """Attach a selector to an actor entity: create-or-reuse the selector node and its has_selector edge.

    An analyst link is knowledge about a real-world thing, not an observation in
    one ingest -- it carries no dataset. The selector node is dataset-agnostic
    and the ``has_selector`` edge is a manual, dataset-agnostic link.
    """

    selector_type: SelectorType
    selector_subtype: SelectorSubtype | None = Field(default=None)
    raw_value: str = Field(min_length=1, description="The selector as entered by the analyst")
    region_hint: str | None = Field(
        default=None, description="ISO-3166-1 alpha-2 country for phone normalization, e.g. 'US'"
    )


class SelectorRegion(BaseModel):
    """One phone-parsing region the normalizer accepts."""

    code: str = Field(description="ISO-3166-1 alpha-2 country code")
    calling_code: int = Field(description="ITU E.164 country calling code, e.g. 1 for US")


class SelectorOwner(BaseModel):
    """An entity a selector is linked to by `has_selector`, and how that link was made."""

    entity_id: str
    display_name: str | None = Field(default=None, description="None for a person nobody has named yet")
    source: str = Field(description="How the link was made, e.g. 'manual' or 'selector_inference'")


class OwnedSelector(BaseModel):
    """A selector linked to an entity by `has_selector`."""

    owner_id: str = Field(description="The entity that owns the selector")
    selector_id: str = Field(description="The selector entity, e.g. an email address node")
    display_name: str
    selector_type: SelectorType
    normalized_value: str = Field(description="Canonical form, the key `location.selector_value` matches")


class HeaderAddress(BaseModel):
    """An email address seen in headers under a display name, and who owns it."""

    entity_id: str = Field(description="The address selector entity")
    address: str
    names: list[str] = Field(default_factory=list, description="Display names seen next to it in headers")
    email_count: int = Field(default=0, description="Emails with this address in a header under the name")
    linked_to: str | None = Field(default=None, description="Owning entities' names; null when unlinked")


class SelectorEvidence(BaseModel):
    """What the data says about who uses a selector -- the basis for linking it to someone."""

    entity_id: str = Field(description="The selector entity, e.g. an email address node")
    display_name: str
    email_count: int = Field(default=0, description="Emails with this address in a header")
    names: list[str] = Field(default_factory=list, description="Display names seen next to it in headers")
    linked_to: list[SelectorOwner] = Field(default_factory=list)
    is_role_address: bool = Field(
        default=False, description="Shared/automated mailbox (info@, noreply@) that sends under other people's names"
    )
