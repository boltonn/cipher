from datetime import datetime

from pydantic import Field

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas._base.common import PageParams, PaginatedResponse
from cipher.schemas._base.review import MatchSortField, ReviewableMixin, ReviewDecision, ReviewStatus

# Back-compat aliases -- prefer the shared names from `cipher.schemas._base.review`.
FaceMatchStatus = ReviewStatus
FaceMatchSortField = MatchSortField


class FaceMatchMethod(StrEnum):
    """How a candidate match was proposed."""

    AUTOMATIC_SIMILARITY = "automatic_similarity"
    AUTOMATIC_CLUSTERING = "automatic_clustering"
    MANUAL = "manual"


class FaceMatchBase(BaseModel):
    """Base face match schema."""

    face_id: str = Field(description="The face being matched")
    person_id: str = Field(description="The person it may be")
    similarity_score: float = Field(
        ge=0,
        le=1,
        description="Similarity between the face embedding and the person's representative embedding",
    )
    match_method: FaceMatchMethod = FaceMatchMethod.AUTOMATIC_SIMILARITY


class FaceMatchCreate(FaceMatchBase):
    """Face match creation schema, produced by the matching pipeline or an analyst."""

    pass


class FaceMatchReview(ReviewDecision):
    """Schema for an analyst resolving a candidate match."""

    pass


class FaceMatch(ReviewableMixin, FaceMatchBase):
    """Face match model for API responses."""

    id: str = Field(description="Unique identifier")
    date_created: datetime = Field(description="When the record was created")

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "d97a4c02-6b1e-4f85-90d3-2c8e5f7b1a46",
                "face_id": "91c4e7d8-b205-4f3a-8d69-0e5a7b3f1c42",
                "person_id": "c3a95e17-4d82-4b6f-8f90-a27e51c0d83b",
                "similarity_score": 0.86,
                "match_method": "automatic_similarity",
                "status": "confirmed",
                "reviewed_by": "d06f8b23-5e71-4c9a-a7f8-34b1e9c20d56",
                "reviewed_at": "2026-05-16T14:05:00Z",
                "review_note": "Same jacket as in the profile photo",
                "date_created": "2026-05-15T08:30:00Z",
            },
        },
    }


class FaceMatchSearchParameters(PageParams):
    """Parameters for listing/searching face matches."""

    face_id: str | None = Field(default=None, description="The face being matched")
    person_id: str | None = Field(default=None, description="The person it may be")
    status: ReviewStatus | None = Field(ReviewStatus.PENDING, description="Filter by review status")
    min_similarity: float | None = Field(default=None, ge=0, le=1)
    limit: int = Field(10, ge=1, le=100)
    sort_by: MatchSortField = Field(MatchSortField.SIMILARITY_SCORE)


class PaginatedFaceMatchesResponse(PaginatedResponse):
    """Paginated response for face matches."""

    data: list[FaceMatch] = Field(..., description="List of face matches")
