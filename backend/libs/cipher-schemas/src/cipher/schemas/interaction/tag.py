"""Tags: who or what put a tag on something, and when.

`tag` is the source of truth. The `tags` / `negative_tags` / `tag_scores`
columns on `image`, `file`, `entity` and `event` are read copies kept in sync by the tag
repository, so filtering and display never pay for the provenance.
"""

from datetime import datetime

from pydantic import Field

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas._base.common import ModelTagType
from cipher.schemas.graph.event import EVENT_FILE_TAG
from cipher.schemas.ingestion.enrichment import EnrichmentType


class TagTargetType(StrEnum):
    """What a tag is on.

    `content` is file bytes, keyed by `sha256` -- every copy of a file (and its `image`
    row) shares one set of tags. `entity` covers every entity type (person, organization,
    location, selector); person and location records mirror their entity's tags.
    """

    CONTENT = "content"
    ENTITY = "entity"
    EVENT = "event"


class TagSourceType(StrEnum):
    """Who or what made a tag decision."""

    USER = "user"
    MODEL = "model"


UNKNOWN_TAG_SOURCE = "unknown"
"""`source_name` for tags that existed before provenance was recorded."""


class TagSource(BaseModel):
    """Who or what is making a tag decision: a user (by id) or a model (by name/version)."""

    type: TagSourceType
    name: str

    @classmethod
    def user(cls, user_id: str) -> "TagSource":
        """A signed-in user's decision."""
        return cls(type=TagSourceType.USER, name=user_id)

    @classmethod
    def model(cls, name: str) -> "TagSource":
        """A model's decision, e.g. `clip:ViT-B-32` or an LLM id."""
        return cls(type=TagSourceType.MODEL, name=name)


class Tag(BaseModel):
    """One source's decision about one tag on one target."""

    id: str = Field(description="Unique identifier")
    target_type: TagTargetType
    target_id: str = Field(description="sha256 for content; the entity / event id otherwise")
    tag: str = Field(description="The tag's label")
    label: ModelTagType | None = Field(default=None, description="positive / negative; null for a score only")
    score: float | None = Field(default=None, ge=0, le=1, description="A model's confidence the tag applies")
    source_type: TagSourceType
    source_name: str = Field(description="User id for a user; model name/version for a model")
    date_updated: datetime = Field(description="When the record was last changed")


class TagLabelAuthorsRequest(BaseModel):
    """Which other users labelled `tag` on these targets (asked before clearing it in bulk)."""

    target_type: TagTargetType
    target_ids: list[str] = Field(min_length=1, max_length=10_000)
    tag: str = Field(min_length=1, description="The tag's label")


class TagPublic(Tag):
    """A tag with a display name for its source."""

    source_display_name: str = Field(description="The user's name, or the model name")


class TagStats(BaseModel):
    """How one tag is used on one kind of target: analyst labels, model output, and your share."""

    tag: str = Field(description="The tag's label")
    target_type: TagTargetType
    labelled: int = Field(description="Targets an analyst labelled with the tag")
    rejected: int = Field(description="Targets an analyst said are not the tag")
    predicted: int = Field(description="Targets a model tagged or scored")
    by_you: int = Field(description="Of the analyst labels, how many are yours")
    date_last_used: datetime


class TagTrainingReadiness(BaseModel):
    """Whether an image tag has enough analyst labels to train its classifier head."""

    tag: str = Field(description="The tag's label")
    positives: int = Field(description="Images an analyst labelled with the tag")
    negatives: int = Field(description="Images an analyst said are not the tag (hard negatives)")
    min_positives: int = Field(description="Positives a head needs before training includes the tag")
    is_ready: bool


HAS_TEXT_TAG = "has_text"
IDENTITY_DOCUMENT_TAG = "identity_document"


class TagDefinitionCreate(BaseModel):
    """A new tag for the shared vocabulary: its name and what it means."""

    name: str = Field(min_length=1, max_length=64)
    target_type: TagTargetType
    description: str = Field(min_length=1, max_length=500)


class TagDefinition(BaseModel):
    """A tag in the vocabulary of one kind of target: what it means, how much it is used, what it starts."""

    name: str
    target_type: TagTargetType
    description: str | None = Field(default=None, description="What the tag means; null for an undescribed tag")
    step: EnrichmentType | None = Field(default=None, description="The step a user's label queues for the content")
    is_built_in: bool = Field(default=False, description="Defined in code (models write it or a step reads it)")
    count: int = Field(default=0, description="Targets tagged or scored with it")


class TagStepStatus(BaseModel):
    """Where a tag's step stands on one piece of content, read after an analyst labels it."""

    tag: str
    step: EnrichmentType
    pending: int = Field(description="Copies of the content waiting for the step")
    found: int = Field(description="Copies where the step already found something (nothing to queue)")


BUILT_IN_TAGS: tuple[TagDefinition, ...] = (
    TagDefinition(
        name=IDENTITY_DOCUMENT_TAG,
        target_type=TagTargetType.CONTENT,
        description="A passport, national ID card, driving licence, visa or residence permit. "
        "Labelling a file queues identity document reading for it.",
        step=EnrichmentType.IDENTITY_DOCUMENT,
        is_built_in=True,
    ),
    TagDefinition(
        name=HAS_TEXT_TAG,
        target_type=TagTargetType.CONTENT,
        description="An image with text worth reading by OCR.",
        is_built_in=True,
    ),
    TagDefinition(
        name=EVENT_FILE_TAG,
        target_type=TagTargetType.CONTENT,
        description="Text about an event someone takes part in (a meeting, trip, booking, gathering).",
        is_built_in=True,
    ),
)
TAG_STEPS: dict[tuple[TagTargetType, str], EnrichmentType] = {
    (tag.target_type, tag.name): tag.step for tag in BUILT_IN_TAGS if tag.step
}
"""Steps a user's positive label queues for the labelled content (e.g. `identity_document`)."""
