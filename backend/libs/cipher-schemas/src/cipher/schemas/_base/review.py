"""Shared vocabulary for analyst-reviewed candidate links.

Face-to-person matches (`face_match`), entity-resolution matches
(`entity_match`), and relationship candidates (`entity_relationship`) are all
the same shape: a system- or analyst-proposed link that sits `pending` until
an analyst confirms or rejects it. They share this status enum, the decision
body an analyst submits, the response-side review-state fields, and the
date/similarity sort axis.

Per-domain modules keep their own `*Method` enum (how the candidate was
proposed differs by domain) and re-export the names below under their old
identifiers for backwards compatibility.
"""

from datetime import datetime

from pydantic import Field

from cipher.schemas._base.base import BaseModel, StrEnum


class ReviewStatus(StrEnum):
    """Review state of a proposed link."""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class MatchSortField(StrEnum):
    """Sort axis shared by the match/candidate review queues."""

    DATE_CREATED = "date_created"
    SIMILARITY_SCORE = "similarity_score"


class ReviewDecision(BaseModel):
    """An analyst confirming or rejecting a proposed link."""

    status: ReviewStatus = Field(description="Must be 'confirmed' or 'rejected'")
    reviewed_by: str | None = Field(
        default=None, description="Set server-side from the signed-in user; ignored from clients"
    )
    review_note: str | None = Field(default=None, description="The reviewer's note")


class ReviewableMixin(BaseModel):
    """Response-side review state carried by every reviewed candidate record."""

    status: ReviewStatus = ReviewStatus.PENDING
    reviewed_by: str | None = Field(default=None, description="Who reviewed it")
    reviewed_at: datetime | None = Field(default=None, description="When it was reviewed")
    review_note: str | None = Field(default=None, description="The reviewer's note")
