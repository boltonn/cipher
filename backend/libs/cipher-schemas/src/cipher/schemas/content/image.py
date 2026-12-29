from datetime import datetime
from typing import Annotated, Any

import numpy as np
from pydantic import BeforeValidator, Field, StringConstraints, field_serializer

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas._base.common import ModelTagType, PageParams, PaginatedResponse
from cipher.schemas.content.search import FoundIn
from cipher.schemas.interaction.tag import BLANK_TAG

IMAGE_EMBEDDING_DIMENSION = 512


class ImageSortField(StrEnum):
    SIMILARITY = "similarity"
    DATE_TAKEN = "date_taken"
    TAG_SCORE = "tag_score"


def _coerce_embedding(v: Any) -> Any:
    """Convert a numpy array to a plain list before `list[float]` validation.

    Pgvector's `Vector` column type deserializes to a numpy array, whose truthiness is
    ambiguous for pydantic's `list[float]` validator.
    """
    return v.tolist() if isinstance(v, np.ndarray) else v


ImageEmbedding = Annotated[
    list[float],
    BeforeValidator(_coerce_embedding),
    Field(min_length=IMAGE_EMBEDDING_DIMENSION, max_length=IMAGE_EMBEDDING_DIMENSION),
]


class ImageBase(BaseModel):
    """Base image schema."""

    width: int = Field(ge=0, description="Width of the image in pixels")
    height: int = Field(ge=0, description="Height of the image in pixels")
    camera_make: str | None = Field(None, description="Camera manufacturer")
    camera_model: str | None = Field(None, description="Camera model")
    focal_length: float | None = Field(None, description="Lens focal length in millimeters")
    aperture: float | None = Field(None, description="Lens aperture (f-number)")
    iso: int | None = Field(None, description="Camera sensor sensitivity")
    date_taken: datetime | None = Field(None, description="Image capture timestamp")
    gps_latitude: float | None = Field(None, ge=-90, le=90, description="EXIF GPS latitude")
    gps_longitude: float | None = Field(None, ge=-180, le=180, description="EXIF GPS longitude")
    gps_altitude: float | None = Field(None, description="Altitude in meters")
    tags: list[str] = Field(default_factory=list, description="Positive labels: the image is this")
    negative_tags: list[str] = Field(
        default_factory=list, description="Negative labels: the image is explicitly not this"
    )
    tag_scores: dict[str, float] = Field(
        default_factory=dict, description="Model confidence (0-1) that a tag applies; a prediction, not a label"
    )
    embedding_model: str | None = Field(None, description="Embedding model name")


class ImageCreate(ImageBase):
    """Image creation schema.

    `id` is the sha256 of the image content -- shared by every file with identical
    bytes, so identical images are only ever embedded/stored once.
    """

    id: str = Field(description="Unique identifier")
    embedding: ImageEmbedding | None = None


class ImageUpdate(BaseModel):
    """Image update schema."""

    tags: list[str] | None = None
    embedding: ImageEmbedding | None = None
    embedding_model: str | None = None


class ImageTagRequest(BaseModel):
    """Label a set of images with one tag.

    `positive` puts the tag in `tags`, `negative` in `negative_tags` (a tag is in
    at most one); omitting `type` clears the label, leaving the images unlabelled.
    Accepting or rejecting a predicted tag is the same call -- the score stays.
    """

    image_ids: list[str] = Field(min_length=1, max_length=10_000)
    tag: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    type: ModelTagType | None = Field(default=None)


class ImageAnnotateRequest(BaseModel):
    """Save a batch of labels for one tag at once -- positive, negative, and cleared images."""

    tag: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    positive: list[str] = Field(default_factory=list, max_length=10_000)
    negative: list[str] = Field(default_factory=list, max_length=10_000)
    cleared: list[str] = Field(default_factory=list, max_length=10_000, description="Images to unlabel")


class ImageTagResult(BaseModel):
    """Outcome of a bulk tag call."""

    updated: int = Field(default=0, description="Images the label was applied to")


class Image(ImageBase):
    """Image model for API responses with embedding.

    `id` (the sha256) identifies the image *content*, which is stored once no matter how
    many files share it. `file_id` identifies which occurrence this particular response is
    about -- it's resolved by the caller/repository at read time (any file with this
    content is an equally valid representative), not stored on the image row itself.
    """

    id: str = Field(description="sha256 of the image content")
    file_id: str = Field(description="A file with this content -- picked at read time, not a stored link")
    embedding: ImageEmbedding | None = None

    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "d573336e6446931b4157df54994708bb3700549f659563dcf2418155e90e8edc",
                "file_id": "5d20c8f7-6b14-4a39-8e7c-2f0a1b9d6e83",
                "width": 4032,
                "height": 3024,
                "camera_make": "Apple",
                "camera_model": "iPhone 14 Pro",
                "focal_length": 6.9,
                "aperture": 1.8,
                "iso": 125,
                "date_taken": "2026-05-14T09:06:12Z",
                "gps_latitude": 41.5021,
                "gps_longitude": -81.6954,
                "gps_altitude": 183.4,
                "tags": ["outdoor", "vehicle"],
                "negative_tags": ["screenshot"],
                "tag_scores": {"outdoor": 0.97, "vehicle": 0.88},
                "embedding_model": "clip-vit-base-patch16",
            },
        },
    }

    @field_serializer("embedding")
    def serialize_embedding(self, v):
        """Convert numpy array embeddings to lists for JSON serialization."""
        if isinstance(v, np.ndarray):
            return v.tolist()
        return v


class ImagePublic(ImageBase):
    """Image model for public API responses (excludes embedding).

    Search/list responses identify an image only by `id` (its sha256) -- content is
    deduplicated across files, and the set of files an image belongs to is fetched
    separately via `GET /images/{id}/files`. `file_id` is populated only when a
    single occurrence is the subject of the response (e.g. `GET /files/{id}/image`).
    """

    id: str = Field(description="sha256 of the image content")
    file_id: str | None = Field(
        default=None, description="A file with this content -- set only for single-occurrence responses"
    )

    model_config = {"from_attributes": True, "json_schema_extra": Image.model_config["json_schema_extra"]}


class BaseImageSearchParameters(PageParams):
    """Base parameters for image search."""

    date_from: datetime | None = Field(None, description="Filter images after this date")
    date_to: datetime | None = Field(None, description="Filter images before this date")
    datasets: list[str] | None = Field(None, description="Dataset IDs to filter")
    filetypes: list[str] | None = Field(None, description="File types to filter")
    found_in: list[FoundIn] | None = Field(
        default=None, description="Held by a file found any of these ways; omit for anywhere"
    )
    tags: list[str] | None = Field(default=None, description="Is any of these tags (by `is_verified`)")
    negative_tags: list[str] | None = Field(default=None, description="Is not any of these tags (by `is_verified`)")
    is_verified: bool | None = Field(
        default=None,
        description="True: an analyst labelled it; False: no label, a model scored it at least (is) or below (is not) "
        "`min_tag_score`; None: either",
    )
    min_tag_score: float = Field(default=0.5, ge=0, le=1, description="Score a predicted tag must reach")
    limit: int = Field(10, description="Number of results to return", ge=1, le=100)
    sort_by: ImageSortField = Field(ImageSortField.DATE_TAKEN, description="Sort field")

    @property
    def hides_blank(self) -> bool:
        """Images tagged `blank` are left out unless `tags` asks for them."""
        return BLANK_TAG not in (self.tags or [])

    model_config = {
        "json_schema_extra": {
            "example": {
                "page": 1,
                "sortBy": "date_taken",
                "sortOrder": "desc",
                "limit": 10,
            }
        }
    }


class ImageSimilaritySearchParameters(BaseImageSearchParameters):
    """Parameters for similarity-based image search."""

    sort_by: ImageSortField = Field(ImageSortField.SIMILARITY, description="Sort field")
    min_similarity: float | None = Field(
        None,
        description="Minimum cosine similarity threshold (0 to 1)",
        ge=0.0,
        le=1.0,
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "page": 1,
                "sortBy": "similarity",
                "minSimilarity": 0,
                "sortOrder": "desc",
                "limit": 10,
            }
        }
    }


class ImageUploadKnnSearchRequest(ImageSimilaritySearchParameters):
    """Search request using uploaded image file."""

    pass


class ImageSimilaritySearchRequest(ImageSimilaritySearchParameters):
    """Search request using embedding vector."""

    embedding: ImageEmbedding = Field(..., description="Embedding vector to search")


class TextImageKnnSearchRequest(ImageSimilaritySearchParameters):
    """Search request using text query."""

    query: str = Field(..., description="Text query to search for similar images")

    model_config = {
        "json_schema_extra": {
            "example": {
                "query": "A scenic view of mountains during sunrise",
                "page": 1,
                "sortBy": "similarity",
                "minSimilarity": 0,
                "sortOrder": "desc",
                "limit": 10,
            }
        }
    }


# Text-to-image (CLIP) scores don't separate a real query from nonsense, so only image-to-image
# search checks discoverable datasets, and only for the same or a near-identical photo.
DISCOVERABLE_IMAGE_SIMILARITY = 0.9


class ImageDiscoverableRequest(ImageSimilaritySearchParameters):
    """Which discoverable datasets hold the same or a near-identical photo to an existing image."""

    image_id: str = Field(..., description="The image searched by")


class ImageIdKnnSearchRequest(ImageSimilaritySearchParameters):
    """Search request using image ID."""

    image_id: str = Field(..., description="ID of image to find similar images")

    model_config = {
        "json_schema_extra": {
            "example": {
                "imageId": "123e4567-e89b-12d3-a456-426614174000",
                "page": 1,
                "sortBy": "similarity",
                "minSimilarity": 0,
                "sortOrder": "desc",
                "limit": 10,
            }
        }
    }


class PaginatedImagesResponse(PaginatedResponse):
    """Paginated response for images."""

    data: list[ImagePublic] = Field(..., description="List of images")


class ImageSimilarityResult(ImagePublic):
    """An image returned from a KNN search, carrying its similarity to the query."""

    similarity_score: float = Field(ge=0, le=1, description="Similarity to the query embedding")


class PaginatedImageSimilarityResponse(PaginatedResponse):
    """Paginated response for image similarity search."""

    data: list[ImageSimilarityResult] = Field(description="List of images with similarity scores")
