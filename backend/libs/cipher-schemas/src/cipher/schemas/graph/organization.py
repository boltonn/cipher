"""Type-specific detail for an `entity` of type organization (1:1 with `entity`)."""

from datetime import datetime

from pydantic import Field, SerializationInfo, field_serializer

from cipher.schemas._base.base import BaseModel, StrEnum, camelize_keys
from cipher.schemas._base.common import PageParams, PaginatedResponse, SortOrder
from cipher.schemas.graph.entity import EntitySummary
from cipher.schemas.graph.entity_relationship import RelationshipCandidateMethod
from cipher.schemas.graph.ontology import EntityType, RelationshipSource, RelationshipType

# Edges that put a person *inside* an organization; any other person<->org edge only connects them.
MEMBERSHIP_RELATIONSHIPS = (RelationshipType.EMPLOYED_BY, RelationshipType.MEMBER_OF)


class OrganizationBase(BaseModel):
    """Base organization detail schema."""

    entity_id: str = Field(description="The entity node this detail belongs to")
    country: str | None = Field(default=None, description="Country the organization is based in, if known")


class OrganizationCreate(OrganizationBase):
    """Organization detail creation schema."""

    pass


class OrganizationUpdate(BaseModel):
    """Organization detail update schema. The parent is set through `/organizations/{id}/sub-units`, not here."""

    country: str | None = Field(default=None, description="Country the organization is based in, if known")


class Organization(OrganizationBase):
    """Organization detail model for API responses."""

    id: str = Field(description="Unique identifier")
    date_created: datetime = Field(description="When the record was created")
    date_updated: datetime = Field(description="When the record was last changed")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "7e1d94b3-2c58-4a6f-9b07-d3f8a5c61e20",
                "entity_id": "7e1d94b3-2c58-4a6f-9b07-d3f8a5c61e20",
                "country": "US",
                "date_created": "2026-05-15T08:30:00Z",
                "date_updated": "2026-05-15T08:30:00Z",
            }
        },
    }


class OrganizationMember(BaseModel):
    """A person tied to an organization by an `employed_by` / `member_of` edge."""

    entity: EntitySummary
    relationship_type: RelationshipType
    role: str | None = Field(default=None)


class OrganizationStructure(BaseModel):
    """An organization's place in the hierarchy plus what hangs off it (all read from edges)."""

    ancestors: list[EntitySummary] = Field(default_factory=list, description="Parent first, then its parent, ...")
    children: list[EntitySummary] = Field(default_factory=list, description="Sub-organizations (`sub_org_of` this one)")
    locations: list[EntitySummary] = Field(default_factory=list, description="`located_in` targets")
    members: list[OrganizationMember] = Field(default_factory=list, description="People employed by / members of it")


class SubUnitsRequest(BaseModel):
    """Organizations to put under one parent (each keeps one parent: an earlier one is replaced)."""

    unit_ids: list[str] = Field(min_length=1, max_length=500)


class SubUnitSkipped(BaseModel):
    entity_id: str
    reason: str = Field(description="Why it can't go under this parent, e.g. the parent already sits below it")


class SubUnitsResult(BaseModel):
    moved: int = Field(description="Units now under the parent")
    skipped: list[SubUnitSkipped] = Field(default_factory=list)


class MovePeopleRequest(BaseModel):
    """People's employment / membership links to repoint at this organization (same chart only)."""

    relationship_ids: list[str] = Field(min_length=1, max_length=500)


class MovePeopleSkipped(BaseModel):
    relationship_id: str
    reason: str = Field(description="Why the link can't move, e.g. its organization is in another chart")


class MovePeopleResult(BaseModel):
    moved: int = Field(description="Links now pointing at the organization")
    skipped: list[MovePeopleSkipped] = Field(default_factory=list)


class OrganizationTreeNode(BaseModel):
    """One organization in a hierarchy, pointing at its parent (`sub_org_of`)."""

    entity: EntitySummary
    parent_id: str | None = Field(default=None, description="Entity id of the parent unit; None for the root")
    suggestion_id: str | None = Field(
        default=None, description="Pending `sub_org_of` suggestion that would attach this unit; None once confirmed"
    )
    tags: list[str] = Field(default_factory=list, description="The unit's entity tags (company, division, office...)")
    member_count: int = Field(default=0, description="People employed by / members of this unit directly")
    connected_count: int = Field(default=0, description="People tied to this unit by any other edge")


class OrganizationTree(BaseModel):
    """The whole hierarchy an organization sits in, from its top-most ancestor down (flat, parent-linked)."""

    root_id: str
    nodes: list[OrganizationTreeNode]


class OrganizationAffiliation(StrEnum):
    """How a person relates to an organization unit."""

    MEMBER = "member"
    CONNECTED = "connected"


class OrganizationPeopleSortField(StrEnum):
    DISPLAY_NAME = "display_name"
    ROLE = "role"
    UNIT = "unit"
    RELATIONSHIP_TYPE = "relationship_type"
    SOURCE = "source"
    MENTION_COUNT = "mention_count"
    FILE_COUNT = "file_count"
    DATE_OBSERVED_END = "date_observed_end"


class OrganizationPeopleParameters(PageParams):
    """Filters for the people within / connected to an organization unit."""

    include_sub_units: bool = Field(default=True, description="Also include people on every unit below this one")
    dataset_ids: list[str] | None = Field(default=None, description="Only edges found in these datasets")
    relationship_types: list[RelationshipType] | None = Field(default=None)
    sources: list[RelationshipSource] | None = Field(default=None)
    query: str | None = Field(default=None, description="Substring match on the person's name")
    role: str | None = Field(default=None, description="Substring match on the edge's role/title")
    unit: str | None = Field(default=None, description="Substring match on the unit's name")
    is_verified: bool | None = Field(default=None)
    limit: int = Field(default=50, ge=1, le=200)
    sort_by: OrganizationPeopleSortField = Field(default=OrganizationPeopleSortField.DISPLAY_NAME)
    sort_order: SortOrder = Field(default=SortOrder.ASC)


class OrganizationPerson(BaseModel):
    """One person<->unit edge: a person can appear once per unit/edge they hold."""

    relationship_id: str
    person: EntitySummary
    unit: EntitySummary
    relationship_type: RelationshipType
    affiliation: OrganizationAffiliation
    role: str | None = Field(default=None)
    source: RelationshipSource
    mention_count: int = Field(default=0, description="Mentions resolved to the person")
    file_count: int = Field(default=0, description="Distinct files those mentions are in")
    date_observed_start: datetime | None = Field(default=None)
    date_observed_end: datetime | None = Field(default=None)


class OrganizationSuggestion(BaseModel):
    """A pending suggestion on an organization unit, awaiting review.

    `entity` is a person (`employed_by` / `member_of` the unit) or a sub-organization (`sub_org_of` it).
    """

    candidate_id: str
    entity: EntitySummary
    unit: EntitySummary
    relationship_type: RelationshipType
    method: RelationshipCandidateMethod
    role: str | None = Field(default=None)
    confidence: float
    explanation: dict | None = Field(default=None, description="Why it was proposed (e.g. the email-domain numbers)")

    @field_serializer("explanation")
    def _camel_explanation(self, explanation: dict | None, info: SerializationInfo) -> dict | None:
        return camelize_keys(explanation) if explanation is not None and info.by_alias else explanation


class PaginatedOrganizationPeople(PaginatedResponse):
    data: list[OrganizationPerson]


class NameSuggestionSide(BaseModel):
    """One end of a name-level suggestion: a name as extracted, and what it might be."""

    name: str = Field(description="The name as written (most common spelling)")
    normalized_value: str = Field(description="The name group's key (what resolution groups by)")
    entity_type: EntityType
    entity: EntitySummary | None = Field(default=None, description="Already resolved to this entity")
    entity_is_provisional: bool = Field(default=False, description="`entity` was auto-created, not yet confirmed")
    guess: EntitySummary | None = Field(default=None, description="The resolver's best guess (Resolve queue)")
    guess_score: float | None = Field(default=None)
    owner: EntitySummary | None = Field(
        default=None, description="The person who owns the sending address the signature was confirmed against"
    )
    owner_address: str | None = Field(default=None)
    unresolved_mentions: int = Field(default=0, description="Unresolved mentions of this name in the dataset")


class NameSuggestion(BaseModel):
    """A signature / membership relationship whose names are not both settled yet (one row per name pair)."""

    dataset_id: str = Field(description="Dataset this belongs to")
    extractor: str = Field(description="What produced it: `signature` or `membership`")
    relationship_type: RelationshipType
    source: NameSuggestionSide
    target: NameSuggestionSide
    role: str | None = Field(default=None)
    sightings: int = Field(description="Emails that state it")
    mention_relationship_ids: list[str] = Field(description="The mention relations behind it (for sources)")


class NameSuggestionChoice(BaseModel):
    """The reviewer's answer for one side: an existing entity, or None to create one named `display_name`."""

    normalized_value: str
    entity_type: EntityType
    entity_id: str | None = Field(default=None)
    display_name: str = Field(max_length=512)


class NameSuggestionAccept(BaseModel):
    """Accept a name-level suggestion: settle both names, confirm the entities, and add the edge."""

    dataset_id: str = Field(description="Dataset this belongs to")
    relationship_type: RelationshipType
    source: NameSuggestionChoice
    target: NameSuggestionChoice
    role: str | None = Field(default=None)
    mention_relationship_ids: list[str] = Field(min_length=1, max_length=1000)


class NameSuggestionAccepted(BaseModel):
    source_entity_id: str
    target_entity_id: str
    created_entity_ids: list[str] = Field(default_factory=list)


class NameSuggestionDismiss(BaseModel):
    """Dismiss a name-level suggestion; its names stay in the Resolve queue."""

    mention_relationship_ids: list[str] = Field(min_length=1, max_length=1000)
