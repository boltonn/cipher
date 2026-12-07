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
from cipher.schemas.graph.ontology import GraphNodeType, RelationshipSource, RelationshipType, SelectorType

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
    SHARED_CONTACTS = "shared_contacts"  # an unowned address talks to the same people as one person's addresses


class EntityRelationshipBase(BaseModel):
    """Base confirmed-edge schema."""

    dataset_id: str | None = Field(
        default=None,
        description="Dataset the edge belongs to; None when it spans datasets (e.g. two person bridge nodes)",
    )
    src_entity_id: str
    dst_entity_id: str
    relationship_type: RelationshipType
    directed: bool = Field(default=True)
    weight: float | None = Field(default=None, description="Optional strength/frequency of the edge")
    source: RelationshipSource = Field(default=RelationshipSource.EXTRACTION)
    attributes: dict = Field(default_factory=dict, description="Edge-specific data, e.g. role title")
    date_observed_start: datetime | None = Field(default=None)
    date_observed_end: datetime | None = Field(default=None)


class EntityRelationshipCreate(EntityRelationshipBase):
    """Confirmed-edge creation schema."""

    pass


class EntityRelationship(EntityRelationshipBase):
    """Confirmed-edge model for API responses."""

    id: str
    date_created: datetime
    date_updated: datetime
    reviewed_by: str | None = Field(default=None, description="The analyst who added, edited or accepted it")
    date_reviewed: datetime | None = Field(default=None)

    model_config = {"from_attributes": True}


class RelationshipCandidateBase(BaseModel):
    """Base proposed-edge schema."""

    dataset_id: str
    src_entity_id: str
    dst_entity_id: str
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

    id: str
    date_created: datetime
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

    src_entity_id: str | None = Field(default=None)
    dst_entity_id: str | None = Field(default=None)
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
    """A traversal node: an entity, or an event reached through a `participant_in` edge."""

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

    dataset_id: str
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
    """What an analyst may change on a stored relationship."""

    relationship_type: RelationshipType | None = Field(default=None)
    weight: float | None = Field(default=None, ge=0)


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

    src_entity_id: str
    dst_entity_id: str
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
