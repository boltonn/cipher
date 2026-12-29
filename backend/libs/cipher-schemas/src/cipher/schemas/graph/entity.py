"""The thin supertype node of the knowledge graph.

An `Entity` is the stable identity that mentions and relationships point at.
Type-specific detail lives in a 1:1 detail row (`organization`, `location`,
`selector`, and the existing `person` table), reached via `entity_id`.
"""

from datetime import date, datetime
from typing import Any

from pydantic import Field, SerializationInfo, field_serializer, field_validator

from cipher.schemas._base.base import BaseModel, EnumStr, StrEnum, camelize_keys
from cipher.schemas._base.common import PageParams, PaginatedResponse, SortOrder
from cipher.schemas.graph.mention import Mention
from cipher.schemas.graph.ontology import (
    EntitySource,
    EntityType,
    MentionSource,
    RelationshipType,
    SelectorSubtype,
    SelectorType,
)
from cipher.schemas.graph.resolution_feature import ResolutionFeature

# Types the resolver can mint a provisional entity for (and `dedupe-entities` merges).
NAME_ENTITY_TYPES = frozenset({EntityType.PERSON, EntityType.ORGANIZATION, EntityType.LOCATION})


class EntitySortField(StrEnum):
    DISPLAY_NAME = "display_name"
    DATE_CREATED = "date_created"
    DATE_UPDATED = "date_updated"
    MENTION_COUNT = "mention_count"
    FILE_COUNT = "file_count"
    EVIDENCE = "evidence"
    RELEVANCE = "relevance"


class EntityBase(BaseModel):
    """Base entity schema."""

    dataset_ids: list[str] = Field(
        default=[], description="Every dataset or deck it belongs to; a member of any one can see it"
    )
    entity_type: EntityType
    display_name: str | None = Field(
        default=None, max_length=512, description="Primary human-readable label; None for a person nobody has named yet"
    )
    aliases: list[str] = Field(default_factory=list, description="Known alternate surface forms")
    tags: list[str] = Field(default_factory=list, description="Free-form analyst tags")
    notes: str | None = Field(default=None, description="Analyst notes")
    source: EntitySource = Field(default=EntitySource.EXTRACTION, description="How this node was created")
    is_verified: bool = Field(default=False, description="An analyst has confirmed this as a distinct entity")


class EntityCreate(EntityBase):
    """Entity creation schema. The `entity` row id and normalized name are set by the datastore."""

    dataset_ids: list[str] = Field(min_length=1, description="Every dataset or deck it belongs to (at least one)")

    @field_validator("display_name")
    @classmethod
    def _collapse_whitespace(cls, value: str | None) -> str | None:
        """A name taken from a span that wraps a line ("Dinner Theater", newline, "Restaurant") is one line."""
        return " ".join(value.split()) or None if value is not None else None

    @field_validator("aliases")
    @classmethod
    def _collapse_alias_whitespace(cls, value: list[str]) -> list[str]:
        return [" ".join(alias.split()) for alias in value if alias.strip()]


class EntityUpdate(BaseModel):
    """Entity update schema."""

    display_name: str | None = Field(default=None, max_length=512)
    aliases: list[str] | None = Field(default=None)
    tags: list[str] | None = Field(default=None)
    notes: str | None = Field(default=None)
    is_verified: bool | None = Field(default=None)


class EntityBatchRequest(BaseModel):
    """A set of entities to act on at once (bulk verify)."""

    entity_ids: list[str] = Field(min_length=1, max_length=500)


class EntityAttachRequest(EntityBatchRequest):
    """Entities to add to a dataset or deck the caller is a member of."""

    dataset_id: str = Field(description="The dataset or deck to add them to")


class EntityAttachResult(BaseModel):
    """How many of the entities were added (the rest were already there or not visible)."""

    attached: int


class EntityRetypeRequest(EntityBatchRequest):
    """Auto-created entities to change to another type (person / organization / product / group / location)."""

    entity_type: EntityType


class EntityMergeRequest(BaseModel):
    """Auto-created entities to fold into the path entity."""

    source_ids: list[str] = Field(min_length=1, max_length=100)
    choices: dict[str, Any] = Field(
        default_factory=dict,
        description="Value to keep per conflicting person field (`dateOfBirth`, `sex`), after a 409 `mergeConflict`",
    )


class UnresolveNameRequest(BaseModel):
    """A resolved name group to send back to the Resolve queue."""

    normalized_value: str


class Entity(EntityBase):
    """Entity model for API responses."""

    id: str = Field(description="Unique identifier")
    display_name_normalized: str = Field(description="Case/diacritic-folded display_name for fuzzy match")
    is_provisional: bool = Field(
        default=False, description="Auto-created by the resolver, not yet merged into another entity or promoted"
    )
    person_id: str | None = Field(default=None, description="The person row (same id) for a person entity")
    location_id: str | None = Field(default=None, description="Bridge to the location table, if any")
    event_id: str | None = Field(default=None, description="The event (same id) an analyst added to the graph")
    selector_type: SelectorType | None = Field(
        default=None, description="Broad selector family; only set for entity_type=selector"
    )
    selector_subtype: SelectorSubtype | None = Field(
        default=None, description="Specific provider/network; only set for entity_type=selector"
    )
    region_hint: str | None = Field(
        default=None, description="Selector's country (ISO alpha-2), set only when the value states it (`+44 …`)"
    )
    date_created: datetime = Field(description="When the record was created")
    date_updated: datetime = Field(description="When the record was last changed")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "c3a95e17-4d82-4b6f-8f90-a27e51c0d83b",
                "dataset_ids": ["6f1d2c34-8a5b-4e07-9c21-3b7f5a9e0d12"],
                "entity_type": "person",
                "display_name": "Greg Wexley",
                "display_name_normalized": "greg wexley",
                "aliases": ["Gregory Wexley", "G. Wexley"],
                "tags": ["driver"],
                "notes": "Runs deliveries to the Larkfield depot",
                "source": "extraction",
                "is_verified": True,
                "is_provisional": False,
                "person_id": "c3a95e17-4d82-4b6f-8f90-a27e51c0d83b",
                "location_id": None,
                "event_id": None,
                "selector_type": None,
                "selector_subtype": None,
                "region_hint": None,
                "date_created": "2026-05-15T08:30:00Z",
                "date_updated": "2026-05-16T14:05:00Z",
            },
        },
    }


def entity_label(display_name: str | None) -> str:
    """An entity's name for text (agent answers, citations); an unnamed person reads "Unnamed person"."""
    return display_name or "Unnamed person"


class EntitySummary(BaseModel):
    """Lightweight entity reference for graph nodes and related-entity lists."""

    id: str = Field(description="Unique identifier")
    entity_type: EntityType
    display_name: str | None = None
    is_verified: bool = False
    is_provisional: bool = Field(default=False, description="Auto-created by the resolver, not yet verified or merged")

    model_config = {"from_attributes": True}


class EntitySearchParameters(PageParams):
    """Parameters for listing/searching entities."""

    query: str | None = Field(default=None, description="Fuzzy match against display_name/aliases")
    dataset_ids: list[str] | None = Field(default=None, description="Entities in any of these datasets")
    entity_type: EntityType | None = Field(default=None)
    selector_type: SelectorType | None = Field(default=None, description="Only for entity_type=selector")
    selector_subtype: SelectorSubtype | None = Field(
        default=None, description="Only for entity_type=selector (telegram, btc_address, ...)"
    )
    tags: list[str] | None = Field(default=None, description="Entities with any of these tags")
    negative_tags: list[str] | None = Field(default=None, description="Entities with none of these tags")
    is_verified: bool | None = Field(default=None)
    provisional: bool | None = Field(
        default=None, description="Auto-created by the resolver and not yet verified or merged (selectors excluded)"
    )
    exclude_source_tags: list[str] | None = Field(
        default=None,
        description="Only entities with a mention in a file carrying none of these source tags (e.g. `promotions`)",
    )
    country: str | None = Field(
        default=None, description="Country: an organization's or location's detail row, or a selector's region_hint"
    )
    has_country: bool | None = Field(
        default=None, description="True = a country is known (as for `country`), False = none is"
    )
    is_top_level: bool | None = Field(
        default=None,
        description="Organizations: True = no parent unit within `dataset_ids`, False = only units of another",
    )
    min_mentions: int | None = Field(
        default=None, ge=1, description="Only entities with at least this many mentions (in `dataset_ids`)"
    )
    sources: list[MentionSource] | None = Field(
        default=None, description="Only entities with a mention found by any of these sources (`mention.extractor`)"
    )
    date_of_birth_from: date | None = Field(default=None, description="Person detail: born on/after")
    date_of_birth_to: date | None = Field(default=None, description="Person detail: born on/before")
    limit: int = Field(default=10, ge=1, le=100)
    sort_by: EntitySortField = Field(default=EntitySortField.DISPLAY_NAME)
    sort_order: SortOrder = Field(default=SortOrder.ASC)


class EntitySearchResult(EntitySummary):
    """An entity returned from a resolution/fuzzy search, with why it matched."""

    display_name: str = Field(description="The name it was found by (a name search never finds an unnamed entity)")
    match_reason: str = Field(description="e.g. 'exact selector', 'name trigram', 'name embedding'")
    score: float = Field(ge=0, le=1, description="Blended match confidence")


class MergeSuggestion(BaseModel):
    """An entity an auto-created entity may be a duplicate of -- confirm the match row to merge it in."""

    match_id: str = Field(description="The pending merge `entity_match` row")
    entity_id: str = Field(description="The entity it would merge into")
    entity_name: str
    entity_type: EntityType
    entity_is_provisional: bool
    similarity_score: float
    features: list[ResolutionFeature] = Field(default=[], description="The signals that agree, strongest first")


class EntityListItem(Entity):
    """An entity row in the dataset table, with the evidence behind it and its open review work."""

    mention_count: int = Field(default=0, description="Mentions resolved to this entity in the dataset")
    file_count: int = Field(default=0, description="Distinct files those mentions are in")
    is_correspondent: bool = Field(default=False, description="Named in an email's from / to / cc header")
    relationship_count: int = Field(default=0, description="Edges touching this entity")
    pending_match_count: int = Field(
        default=0, description="Pending entity_match rows naming this entity (Resolve queue + merge candidates)"
    )
    sub_unit_count: int = Field(default=0, description="Organizations: units directly below this one")
    merge_suggestions: list[MergeSuggestion] = Field(
        default_factory=list, description="Entities it may duplicate, best first (auto-created entities only)"
    )


class PaginatedEntitiesResponse(PaginatedResponse):
    """Paginated response for entities."""

    data: list[EntityListItem] = Field(description="List of entities")


class BreakdownItem(BaseModel):
    """One (label, count) pair for a dataset breakdown chart."""

    key: EnumStr
    count: int


class EntityBreakdown(BaseModel):
    """Counts of a dataset's entities by type / selector type / selector subtype, for the dataset view."""

    total: int
    by_entity_type: list[BreakdownItem]
    by_selector_type: list[BreakdownItem]
    by_selector_subtype: list[BreakdownItem]


class RelatedEntity(BaseModel):
    """One edge in an entity profile: a neighbour plus how it connects."""

    relationship_id: str | None = Field(default=None, description="The stored edge, for editing it")
    relationship_type: RelationshipType
    direction: str = Field(description="'out' if this entity is the edge source, else 'in'")
    attributes: dict = Field(default_factory=dict, description="Edge attributes, e.g. {'role': 'father'}")
    entity: EntitySummary
    weight: int | None = Field(default=None, description="Edge weight (for emailed, the emails sent that way)")
    date_observed_start: datetime | None = Field(default=None, description="Earliest date the evidence shows it")
    date_observed_end: datetime | None = Field(default=None, description="Latest date the evidence shows it")
    mention_count: int | None = Field(
        default=None, description="For selector neighbours: mentions carrying the selector's normalized value"
    )
    selector_type: SelectorType | None = Field(default=None, description="For selector neighbours")
    selector_subtype: SelectorSubtype | None = Field(default=None, description="For selector neighbours")
    normalized_value: str | None = Field(default=None, description="For selector neighbours")

    @field_serializer("attributes")
    def _camel_attributes(self, attributes: dict, info: SerializationInfo) -> dict:
        return camelize_keys(attributes) if info.by_alias else attributes


class RelatedEntitySort(StrEnum):
    WEIGHT = "weight"
    RECENT = "recent"
    NAME = "name"


class RelatedEntitySearchParameters(PageParams):
    """Parameters for the paginated neighbours-of-an-entity view."""

    direction: str = Field(default="both", description="'both' | 'out' | 'in'")
    relationship_type: RelationshipType | None = Field(default=None)
    entity_type: EntityType | None = Field(default=None, description="Only neighbours of this type")
    exclude_entity_type: EntityType | None = Field(default=None, description="Leave out neighbours of this type")
    sort: RelatedEntitySort = Field(default=RelatedEntitySort.WEIGHT)
    limit: int = Field(default=25, ge=1, le=200)


class PaginatedRelatedEntitiesResponse(PaginatedResponse):
    """Paginated neighbours of an entity, each with its connecting edge."""

    data: list[RelatedEntity] = Field(description="Neighbouring entities and their edges")


class SelectorSource(BaseModel):
    """Where a selector's value was found by one extractor: how many files, and the file when there is just one."""

    source: MentionSource = Field(description="What found it")
    file_count: int = Field(description="Distinct files (a text and its copies count once)")
    file_id: str | None = Field(default=None, description="The file (its earliest copy) when `file_count` is 1")
    focus_offset: int | None = Field(default=None, description="First text offset in that file, for a text span")


class SelectorMention(BaseModel):
    """A linked selector plus how many mentions carry its normalized value.

    The count spans every dataset and includes still-unresolved mentions, so a
    freshly linked selector immediately shows where its value already appears.
    """

    entity_id: str
    selector_type: SelectorType | None = None
    selector_subtype: SelectorSubtype | None = None
    normalized_value: str | None = None
    mention_count: int = 0
    sent_count: int = Field(default=0, description="Distinct files where this address is a From/Sender header (email)")
    received_count: int = Field(
        default=0, description="Distinct files where this address is a To/Cc/Bcc header (email)"
    )
    sources: list[SelectorSource] = Field(default_factory=list, description="Where the value was found, by extractor")


class PaginatedLinkedSelectorsResponse(PaginatedResponse):
    """One page of the selectors linked to an entity (by name), with each one's usage counts."""

    data: list[EntitySummary] = Field(description="The selector entities")
    selector_mentions: list[SelectorMention] = Field(default_factory=list, description="Usage counts per selector")


class RestrictedEvidenceKind(StrEnum):
    """Evidence about an entity that can sit in content a reader can't see."""

    MENTION = "mention"
    FACE = "face"
    IDENTITY_DOCUMENT = "identity_document"
    EVENT = "event"
    RELATIONSHIP = "relationship"


class GrantingDataset(BaseModel):
    """A discoverable dataset whose membership would show restricted evidence."""

    id: str
    name: str


class RestrictedEvidence(BaseModel):
    """How much evidence of one kind the reader can't see, and which datasets would grant it -- never the evidence."""

    kind: RestrictedEvidenceKind
    count: int = Field(description="Evidence rows held only by datasets the reader can't see")
    datasets: list[GrantingDataset] = Field(
        default_factory=list, description="Discoverable datasets holding it (request access to one)"
    )
    hidden_dataset_count: int = Field(default=0, description="Datasets holding it that aren't discoverable")


class EntityProfile(BaseModel):
    """Aggregate dossier for a single entity."""

    entity: Entity
    detail: dict | None = Field(default=None, description="Type-specific detail row, camelCase")
    selectors: list[EntitySummary] = Field(default_factory=list, description="Linked selector entities")
    selector_mentions: list[SelectorMention] = Field(
        default_factory=list, description="Per-selector count of mentions matching its normalized value"
    )
    mention_counts: dict[EnumStr, int] = Field(
        default_factory=dict, description="Count of mentions keyed by MentionProvenance (text / email_header / ...)"
    )
    file_count: int = Field(default=0, description="Distinct files this entity is mentioned in")
    related_entities: list[RelatedEntity] = Field(
        default_factory=list, description="Highest-weight neighbours (preview; full list is paginated)"
    )
    related_total: int = Field(default=0, description="Total non-low-signal edges touching this entity")
    selector_total: int = Field(default=0, description="Total linked selector entities")
    top_mentions: list[Mention] = Field(default_factory=list, description="A few representative mentions")
    face_ids: list[str] = Field(default_factory=list, description="Faces linked via the person bridge")

    @field_serializer("detail")
    def _camel_detail(self, detail: dict | None, info: SerializationInfo) -> dict | None:
        return camelize_keys(detail) if detail is not None and info.by_alias else detail


class AttributeFile(BaseModel):
    """A file holding an attribute value."""

    id: str
    path: str


class AttributeValue(BaseModel):
    """One value the data gives an entity attribute, and the evidence for it."""

    value: str = Field(description="The mentions' normalized value")
    mention_count: int
    file_count: int
    files: list[AttributeFile] = Field(default_factory=list, description="Up to 5 files holding it")
    sources: list[MentionSource] = Field(default_factory=list, description="What found it")


class EntityAttributeValues(BaseModel):
    """Every value the data gives one attribute of an entity ("also seen"), most evidence first."""

    attribute: str = Field(description="e.g. date_of_birth, sex, nationality, place_of_birth")
    values: list[AttributeValue]
    chosen: list[str] = Field(
        default_factory=list,
        description="The entity's stored value(s): a person's date of birth, sex, place of birth or nationalities",
    )
    is_one_value: bool = Field(description="A real entity has only one (the ontology's one-value attributes)")
    is_conflicting: bool = Field(
        description="A one-value attribute with more than one value in the data and none stored (a stored value settles it)"
    )
