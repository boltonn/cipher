"""Image reads and writes the API uses, independent of the backend that stores them.

An image is content keyed by sha256, shared by every file with those bytes. See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas._base.common import ModelTagType, UriResponse
from cipher.schemas.content.image import (
    BaseImageSearchParameters,
    Image,
    ImageCreate,
    ImageSimilaritySearchRequest,
    ImageTagResult,
    ImageUpdate,
    PaginatedImageSimilarityResponse,
    PaginatedImagesResponse,
)
from cipher.schemas.content.results import CaptureMonths
from cipher.schemas.ingestion.file import File


class ImageRepository(ABC):
    """Image lookups, filtered browsing and similarity search, one row per distinct image."""

    @abstractmethod
    async def get_image_by_id(self, image_id: str) -> Image | None:
        """An image by id (sha256), with the id of its first file."""

    @abstractmethod
    async def get_image_by_file_id(self, file_id: str) -> Image | None:
        """The image a file holds."""

    @abstractmethod
    async def get_files_for_image(self, image_id: str) -> list[File]:
        """Every file whose content is this image, by id."""

    @abstractmethod
    async def get_image_uri(self, image_id: str) -> UriResponse | None:
        """Where to download the image from (its first file)."""

    @abstractmethod
    async def get_embedding_by_image_id(self, image_id: str) -> list[float] | None:
        """The image's embedding, if it has been embedded."""

    @abstractmethod
    async def get_embeddings(self, image_ids: list[str]) -> dict[str, list[float]]:
        """Embeddings of the given images that have been embedded, by image id."""

    @abstractmethod
    async def get_filetypes(self, datasets: list[str] | None = None) -> list[str]:
        """The file types images come in, in `datasets` (None: all)."""

    @abstractmethod
    async def get_tags(self, datasets: list[str] | None = None) -> list[str]:
        """The tags images carry -- labelled either way or scored by a model -- in `datasets` (None: all), by name."""

    @abstractmethod
    async def capture_months(self, *, datasets: list[str] | None) -> CaptureMonths:
        """Images per month they were taken, and how many have no capture date."""

    @abstractmethod
    async def search_images(self, request: BaseImageSearchParameters) -> PaginatedImagesResponse:
        """Images by filters (datasets, file types, dates, labels, predictions), sorted and paginated."""

    @abstractmethod
    async def search_similar_images(self, request: ImageSimilaritySearchRequest) -> PaginatedImageSimilarityResponse:
        """Images by inner-product similarity to an embedding, with the same filters."""

    @abstractmethod
    async def delete_image(self, image_id: str) -> bool:
        """Delete image content by ID (sha256) -- removes it for every file that shares it.

        A restricted caller deletes it only when every dataset holding it is one they are a member of.
        """

    @abstractmethod
    async def update_image(self, image_id: str, data: ImageUpdate, *, user_id: str) -> Image | None:
        """Partially update image content -- applies to every file that shares it.

        A `tags` list sets the positive labels as `user_id` (recording only what changed).
        """

    @abstractmethod
    async def tag_images(
        self, *, image_ids: list[str], tag: str, tag_type: ModelTagType | None, user_id: str
    ) -> ImageTagResult:
        """Label images with `tag` as `user_id`: positive or negative (the latest label wins), None clears it."""

    @abstractmethod
    async def annotate_images(
        self, *, tag: str, positive: list[str], negative: list[str], cleared: list[str], user_id: str
    ) -> ImageTagResult:
        """Save one tag's labels for a batch of images as `user_id` in a single transaction."""

    @abstractmethod
    async def upsert_image(self, image: ImageCreate, file_id: str) -> Image:
        """Upsert image content -- insert or update if this sha256 already exists.

        `file_id` is only used to shape the response, not stored.
        """
