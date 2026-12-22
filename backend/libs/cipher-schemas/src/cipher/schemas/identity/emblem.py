"""Emblems: logos, crests, seals, patches and flags that identify an organization or a club group.

Modelled like faces: one sighting per image content (`image_id` = sha256) with an embedding, assigned to an
owner entity by an analyst or by an exact look-alike of one they assigned, proposed otherwise
(`EmblemMatch`). An emblem never creates a relationship by itself. `docs/emblems.md`.
"""

from datetime import datetime

from pydantic import Field

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas._base.common import PageParams, PaginatedResponse
from cipher.schemas._base.review import ReviewStatus
from cipher.schemas.identity.face import FaceAssignmentMethod

EMBLEM_TAG = "emblem"
EMBLEM_DETECTOR = "clip-zero-shot"
WHOLE_IMAGE = {"x": 0.0, "y": 0.0, "width": 1.0, "height": 1.0}

EmblemAssignmentMethod = FaceAssignmentMethod
EmblemMatchStatus = ReviewStatus


class EmblemMatchMethod(StrEnum):
    """Why an emblem was proposed for an owner."""

    NAME = "name"
    """The owner's name is written in the emblem (OCR of its wordmark)."""
    APPEARANCE = "appearance"
    """It looks like emblems an analyst assigned to the owner."""


class EmblemStatus(StrEnum):
    """Where an emblem stands in review."""

    ASSIGNED = "assigned"
    UNASSIGNED = "unassigned"
    REJECTED = "rejected"


class EmblemBase(BaseModel):
    image_id: str = Field(description="sha256 of the image the emblem is in")
    bounding_box: dict = Field(default=WHOLE_IMAGE, description="Normalized box; the whole image for a logo file")
    detector_model: str | None = Field(default=None, description="What found it")
    detection_confidence: float | None = Field(default=None, ge=0, le=1)
    perceptual_hash: str | None = Field(default=None, description="dHash of the emblem, 64 bits as hex")
    look_alike_group: str | None = Field(
        default=None, description="Set when an analyst separated it: groups only with emblems of the same value"
    )
    wordmark: str | None = Field(default=None, description="Words written in the emblem, as printed")
    suggested_owner: str | None = Field(
        default=None, description="What a model says the emblem identifies (a suggestion, never an assignment)"
    )


class EmblemCreate(EmblemBase):
    dataset_ids: list[str] = Field(default_factory=list)
    embedding: list[float] | None = Field(default=None)
    embedding_model: str | None = Field(default=None)


class Emblem(EmblemBase):
    id: str
    dataset_ids: list[str] = Field(default_factory=list)
    entity_id: str | None = Field(default=None, description="The organization or club it identifies")
    entity_name: str | None = Field(default=None)
    assignment_method: EmblemAssignmentMethod | None = Field(default=None)
    assignment_confidence: float | None = Field(default=None)
    is_representative: bool = Field(default=False)
    is_primary: bool = Field(default=False, description="The owner's avatar")
    date_rejected: datetime | None = Field(default=None)
    rejection_method: EmblemAssignmentMethod | None = Field(default=None)
    file_id: str | None = Field(default=None, description="A file with this image, picked at read time")
    document_count: int = Field(default=0, description="Distinct documents and emails holding this image")
    pending_match_count: int = Field(default=0)
    date_created: datetime
    date_updated: datetime | None = Field(default=None, description="Last change, e.g. its box redrawn")


class EmblemSearchRequest(PageParams):
    datasets: list[str] | None = Field(default=None)
    status: EmblemStatus | None = Field(default=None)
    entity_id: str | None = Field(default=None)
    image_id: str | None = Field(default=None, description="Only emblems in this image (sha256)")
    limit: int = Field(default=48, ge=1, le=200)


class EmblemBox(BaseModel):
    """A box an analyst drew, normalized to the upright image."""

    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(gt=0.005, le=1)
    height: float = Field(gt=0.005, le=1)


class EmblemBoxUpdate(BaseModel):
    bounding_box: EmblemBox


class EmblemDraw(BaseModel):
    image_id: str = Field(description="sha256 of the image it is in")
    bounding_box: EmblemBox


class PaginatedEmblems(PaginatedResponse):
    data: list[Emblem]


class EmblemCluster(BaseModel):
    """Unassigned emblems that look alike: one unidentified mark."""

    emblems: list[Emblem] = Field(description="Most-seen first")
    document_count: int = Field(description="Distinct documents and emails holding any of them")


class EmblemClustersResponse(BaseModel):
    data: list[EmblemCluster]
    total: int


class EmblemMatch(BaseModel):
    id: str
    emblem_id: str
    entity_id: str
    entity_name: str | None = Field(default=None)
    similarity_score: float
    match_method: EmblemMatchMethod
    status: EmblemMatchStatus
    emblem: Emblem | None = Field(default=None)
    date_created: datetime


class EmblemMatchCreate(BaseModel):
    emblem_id: str
    entity_id: str
    similarity_score: float = Field(ge=0, le=1)
    match_method: EmblemMatchMethod


class EmblemMatchSearchRequest(PageParams):
    datasets: list[str] | None = Field(default=None)
    status: EmblemMatchStatus = Field(default=EmblemMatchStatus.PENDING)
    entity_id: str | None = Field(default=None)
    limit: int = Field(default=48, ge=1, le=200)


class PaginatedEmblemMatches(PaginatedResponse):
    data: list[EmblemMatch]


class EmblemAssignRequest(BaseModel):
    """Assign emblems to an owner (an organization or a club group)."""

    emblem_ids: list[str] = Field(min_length=1, max_length=500)
    entity_id: str


class EmblemIdsRequest(BaseModel):
    emblem_ids: list[str] = Field(min_length=1, max_length=500)


class EmblemRegroupRequest(EmblemIdsRequest):
    look_alike_group: str | None = Field(description="The group to put them back in (undo of separate); null = default")


class EmblemSuggestion(BaseModel):
    """One proposed owner for a group of look-alike emblems: accept or reject them together."""

    entity_id: str
    entity_name: str | None = Field(default=None)
    entity_type: str = Field(description="organization, or group for a club")
    match_method: EmblemMatchMethod = Field(description="The strongest reason among the group's proposals")
    similarity_score: float
    match_ids: list[str] = Field(description="Every proposal in the group, one per emblem in `emblems` order")
    emblems: list[Emblem]
    document_count: int
    owner_emblem_id: str | None = Field(default=None, description="The owner's avatar (or another of its emblems)")


class PaginatedEmblemSuggestions(PaginatedResponse):
    data: list[EmblemSuggestion]


class EmblemReviewRequest(BaseModel):
    match_ids: list[str] = Field(min_length=1, max_length=500)
    is_accepted: bool
