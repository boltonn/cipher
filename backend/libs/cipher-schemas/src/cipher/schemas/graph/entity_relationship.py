"""Typed edges between entity nodes: confirmed relationships and review candidates.

Mirrors the face/face_match split -- `EntityRelationship` is an asserted edge,
`RelationshipCandidate` is a proposed edge awaiting analyst review.
"""

from datetime import datetime

from pydantic import Field

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas._base.common import PageParams, PaginatedResponse
from cipher.schemas._base.review import ReviewableMixin, ReviewDecision, ReviewStatus
from cipher.schemas.graph.entity import EntitySummary
from cipher.schemas.graph.ontology import GraphNodeType, PhoneKind, RelationshipSource, RelationshipType, SelectorType

# Back-compat alias -- prefer `ReviewStatus` from `cipher.schemas._base.review`.
RelationshipCandidateStatus = ReviewStatus


class TraversalDirection(StrEnum):
    """Which edge directions to follow from a starting node."""

    OUT = "out"
    IN = "in"
    BOTH = "both"


class RelationshipCandidateMethod(StrEnum):
    """How a proposed edge was generated."""

    CO_MENTION = "co_mention"
    LLM = "llm"
    SELECTOR_INFERENCE = "selector_inference"
    MANUAL = "manual"
    SIGNATURE = "signature"  # an email signature names the sender's employer / unit
    EMAIL_DOMAIN = "email_domain"  # the sender's address domain is one colleagues sign for
    PATRONYMIC = "patronymic"  # a patronymic names the father (Ivan Petrovich -> Pyotr), or a shared one a sibling
    ADDRESS_BLOCK = "address_block"  # an address printed right under the name (a letter, an envelope)
    SHARED_CONTACTS = "shared_contacts"  # an unowned address talks to the same people as one person's addresses
    ADDRESSED_TO = "addressed_to"  # mail addressed to a person lists the phone next to their name
    NAME_PREFIX = "name_prefix"  # an organization's name starts with another's (Rowan Athletics -> Rowan University)


class EntityRelationshipBase(BaseModel):
    """Base confirmed-edge schema."""

    dataset_ids: list[str] = Field(
        default=[],
        description="Every dataset or deck it belongs to; left empty on create, the datasets both ends share",
    )
    src_entity_id: str = Field(description="Entity the relationship starts from")
    dst_entity_id: str = Field(description="Entity it points to")
    relationship_type: RelationshipType
    directed: bool = Field(
        default=True, description="Whether the direction means something (emailed) or not (same_phone)"
    )
    weight: float | None = Field(default=None, description="Optional strength/frequency of the edge")
    source: RelationshipSource = Field(default=RelationshipSource.EXTRACTION)
    attributes: dict = Field(default_factory=dict, description="Edge-specific data, e.g. role title")
    date_observed_start: datetime | None = Field(
        default=None, description="Earliest date the evidence shows it holding"
    )
    date_observed_end: datetime | None = Field(default=None, description="Latest date the evidence shows it holding")


class EntityRelationshipCreate(EntityRelationshipBase):
    """Confirmed-edge creation schema."""

    pass


class EntityRelationship(EntityRelationshipBase):
    """Confirmed-edge model for API responses."""

    id: str = Field(description="Unique identifier")
    date_created: datetime = Field(description="When the record was created")
    date_updated: datetime = Field(description="When the record was last changed")
    reviewed_by: str | None = Field(default=None, description="The analyst who added, edited or accepted it")
    date_reviewed: datetime | None = Field(default=None, description="When an analyst last reviewed it")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "18e0b7c5-d43f-4a92-b6e8-c51f9a2d7034",
                "dataset_ids": ["6f1d2c34-8a5b-4e07-9c21-3b7f5a9e0d12"],
                "src_entity_id": "c3a95e17-4d82-4b6f-8f90-a27e51c0d83b",
                "dst_entity_id": "7e52f0ab-1c96-4835-b3d4-9f08c6a1e27d",
                "relationship_type": "employed_by",
                "directed": True,
                "weight": 3.0,
                "source": "extraction",
                "attributes": {"role": "Driver"},
                "date_observed_start": "2026-03-02T09:00:00Z",
                "date_observed_end": "2026-05-14T07:45:00Z",
                "reviewed_by": "d06f8b23-5e71-4c9a-a7f8-34b1e9c20d56",
                "date_reviewed": "2026-05-16T14:05:00Z",
                "date_created": "2026-05-15T08:30:00Z",
                "date_updated": "2026-05-16T14:05:00Z",
            },
        },
    }


class RelationshipCandidateBase(BaseModel):
    """Base proposed-edge schema."""

    dataset_id: str = Field(description="Dataset this belongs to")
    src_entity_id: str = Field(description="Entity the relationship starts from")
    dst_entity_id: str = Field(description="Entity it points to")
    relationship_type: RelationshipType
    confidence: float = Field(ge=0, le=1)
    method: RelationshipCandidateMethod = RelationshipCandidateMethod.CO_MENTION
    evidence_mention_id: str | None = Field(default=None, description="A mention supporting this edge")
    attributes: dict = Field(
        default_factory=dict, description="Edge attributes to carry onto the entity edge, e.g. role"
    )
    explanation: dict | None = Field(
        default=None, description="Why it was proposed, for the reviewer (method-specific)"
    )


class RelationshipCandidateCreate(RelationshipCandidateBase):
    """Proposed-edge creation schema."""

    pass


class RelationshipCandidate(ReviewableMixin, RelationshipCandidateBase):
    """Proposed-edge model for API responses."""

    id: str = Field(description="Unique identifier")
    date_created: datetime = Field(description="When the record was created")
    src_name: str | None = Field(default=None, description="Display name of `src_entity_id` (read-time only)")
    dst_name: str | None = Field(default=None, description="Display name of `dst_entity_id` (read-time only)")

    model_config = {"from_attributes": True}


class RelationshipReview(ReviewDecision):
    """Schema for an analyst resolving a proposed edge."""

    pass


class RelationshipSearchParameters(PageParams):
    """Parameters for listing an entity's confirmed edges."""

    entity_id: str | None = Field(default=None, description="Edges touching this entity (either endpoint)")
    dataset_id: str | None = Field(default=None)
    relationship_type: RelationshipType | None = Field(default=None)
    direction: TraversalDirection = Field(default=TraversalDirection.BOTH)
    limit: int = Field(default=50, ge=1, le=500)


class RelationshipCandidateSearchParameters(PageParams):
    """Parameters for the relationship review queue."""

    src_entity_id: str | None = Field(default=None, description="Entity the relationship starts from")
    dst_entity_id: str | None = Field(default=None, description="Entity it points to")
    entity_id: str | None = Field(default=None, description="Either end is this entity")
    dataset_id: str | None = Field(default=None)
    status: ReviewStatus | None = Field(default=ReviewStatus.PENDING)
    limit: int = Field(default=25, ge=1, le=100)


class PaginatedRelationshipsResponse(PaginatedResponse):
    """Paginated response for confirmed edges."""

    data: list[EntityRelationship] = Field(description="List of relationships")


class PaginatedRelationshipCandidatesResponse(PaginatedResponse):
    """Paginated response for proposed edges."""

    data: list[RelationshipCandidate] = Field(description="List of relationship candidates")


class GraphNode(EntitySummary):
    """A traversal node: an entity (an event is one once an analyst adds it to the graph)."""

    entity_type: GraphNodeType
    selector_count: int | None = Field(
        default=None, description="Selectors only this actor owns: what consolidation folds into it"
    )
    selector_type: SelectorType | None = Field(default=None, description="Only for selector nodes")


class GraphResponse(BaseModel):
    """Result of a bounded graph traversal."""

    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[EntityRelationship] = Field(default_factory=list)
    truncated: bool = Field(default=False, description="The edge `limit` was hit; only the heaviest edges are here")


class TopConnectionsRequest(BaseModel):
    """Rank the strongest neighbours of a set of seed nodes by edge weight."""

    entity_ids: list[str] = Field(
        min_length=1,
        description="Seed nodes. A person/org also seeds the selectors it `has_selector`-owns; bare selectors "
        "work on their own, so no entity resolution is required",
    )
    relationship_types: list[RelationshipType] | None = Field(
        default=None, description="Edge types to rank; default every weighted type (`WEIGHTED_RELATIONSHIPS`)"
    )
    direction: TraversalDirection = Field(
        default=TraversalDirection.BOTH, description="out = seed -> neighbour, in = neighbour -> seed"
    )
    roll_up: bool = Field(
        default=True, description="Merge a neighbour's selectors into the one person/org that owns them, if any"
    )
    dataset_id: str | None = Field(default=None)
    limit: int = Field(default=15, ge=1, le=100)


class TopConnection(BaseModel):
    """One ranked neighbour and the summed weight of its edges to the seeds."""

    entity: EntitySummary
    weight: float
    relationship_types: list[RelationshipType]
    via: list[EntitySummary] = Field(default=[], description="Neighbour nodes merged into `entity` by roll-up")
    date_first: datetime | None = Field(default=None)
    date_last: datetime | None = Field(default=None)


class TopConnectionsResponse(BaseModel):
    """Seeds (after `has_selector` expansion) and their ranked connections."""

    seeds: list[EntitySummary]
    connections: list[TopConnection]
    edges_without_direction: int = Field(
        default=0, description="Undirected edges skipped because `direction` was out/in"
    )


class RelationshipTableSort(StrEnum):
    WEIGHT = "weight"
    RECENT = "recent"
    TYPE = "type"


class RelationshipTableSearch(PageParams):
    """Stored relationships of a dataset as table rows, optionally only those touching some entities."""

    dataset_id: str = Field(description="Dataset this belongs to")
    entity_ids: list[str] = Field(
        default_factory=list,
        description="Either end is one of these or a selector one of them owns (empty = all)",
    )
    relationship_types: list[RelationshipType] = Field(default_factory=list, description="Empty = all")
    query: str | None = Field(default=None, description="Either end's name contains this")
    sort: RelationshipTableSort = Field(default=RelationshipTableSort.WEIGHT)
    limit: int = Field(default=50, ge=1, le=500)


class RelationshipRow(EntityRelationship):
    """A stored relationship with both ends named, for tables."""

    src: EntitySummary
    dst: EntitySummary


class PaginatedRelationshipRows(PaginatedResponse):
    data: list[RelationshipRow]


class RelationshipUpdate(BaseModel):
    """What an analyst may change on a stored relationship. Dates and phone kind can be cleared with null."""

    relationship_type: RelationshipType | None = Field(default=None)
    weight: float | None = Field(default=None, ge=0)
    date_observed_start: datetime | None = Field(default=None, description="From when it held (lived there since)")
    date_observed_end: datetime | None = Field(default=None, description="Until when it held (moved out)")
    phone_kind: PhoneKind | None = Field(default=None, description="For a person's phone: home, work, mobile or fax")


class RelationshipEvidenceKind(StrEnum):
    """What one piece of a relationship's evidence is."""

    EXTRACTED = "extracted"  # an extractor or an analyst related two spans of one text
    EMAIL = "email"  # an email from one end's address to the other's
    SAME_FIELD = "same_field"  # a name and an identifier in one email header, contact card or email signature
    TABLE = "table"  # rows of a mapped table
    PHOTO = "photo"  # a photo both people's faces are in
    SUGGESTION = "suggestion"  # an accepted suggestion
    ANALYST = "analyst"  # an analyst added or edited the relationship


class RelationshipEvidenceParameters(PageParams):
    """One relationship's evidence: the two ends as drawn (an owner stands for the addresses it owns)."""

    src_entity_id: str = Field(description="Entity the relationship starts from")
    dst_entity_id: str = Field(description="Entity it points to")
    relationship_type: RelationshipType
    limit: int = Field(default=20, ge=1, le=100)


class RelationshipEvidence(BaseModel):
    """One file, photo or decision behind a relationship."""

    kind: RelationshipEvidenceKind
    file_id: str | None = Field(default=None)
    title: str | None = Field(default=None, description="Email subject or file name")
    date_observed: datetime | None = Field(default=None, description="When it happened: sent, taken or decided")
    snippet: str | None = Field(default=None, description="The sentence an extractor read the relationship from")
    detail: str | None = Field(default=None, description="Who or what found it: extractor, method, header field")
    focus_offset: int | None = Field(default=None, description="Character offset of the span to scroll to")
    reviewer_name: str | None = Field(default=None, description="The analyst who accepted or added it")


class PaginatedRelationshipEvidence(PaginatedResponse):
    """A relationship's evidence, newest first."""

    data: list[RelationshipEvidence]
