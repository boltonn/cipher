"""File reads and writes the API uses, independent of the backend that stores them.

See docs/datastores.md.
"""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from datetime import datetime

from cipher.schemas._base.common import ModelTagType
from cipher.schemas.content.search import FiletypeFacet, SourceFacets
from cipher.schemas.ingestion.enrichment import EnrichmentType, FiletypeSelection
from cipher.schemas.ingestion.estimation import CandidateCounts, OcrPages, TextSize
from cipher.schemas.ingestion.file import (
    File,
    FileBrowserItem,
    FileBrowserRequest,
    FileBrowserResponse,
    FileBrowserType,
    FileCreate,
    FiletypeCoverage,
    FolderListing,
    PaginatedFileResponse,
)
from cipher.schemas.interaction.tag import TagSource


def file_browser_item(file: File, *, member_count: int = 0) -> FileBrowserItem:
    """A file as a row of the file browser."""
    return FileBrowserItem(
        **file.model_dump(include=set(FileBrowserItem.model_fields) - {"type", "member_count"}),
        type=FileBrowserType.FILE,
        member_count=member_count,
    )


def folder_browser_item(*, path: str, name: str) -> FileBrowserItem:
    """The folder `name` inside `path` as a row of the file browser."""
    parent = path.rstrip("/")
    return FileBrowserItem(
        type=FileBrowserType.DIRECTORY,
        filename=name,
        path=f"{parent}/{name}" if parent else f"/{name}",
        uri="",
        device=None,
        filetype_group="",
        filetype="",
        filetype_name=None,
        md5="",
        sha256="",
        mime_type="",
        size=0,
        date_created=None,
        date_last_updated=None,
    )


class FileRepository(ABC):
    """File lookups, folder browsing and metadata search."""

    @abstractmethod
    async def get_file_by_id(self, file_id: str) -> File | None:
        """A file by id."""

    @abstractmethod
    async def list_children(self, *, parent_id: str, limit: int = 500, attachments_only: bool = False) -> list[File]:
        """Files found inside a file (email attachments, archive members), in path order.

        Args:
            parent_id: The email or archive.
            limit: Most files to return.
            attachments_only: Only an email's true attachments, not the images its body shows.
        """

    @abstractmethod
    async def sha256s_in_datasets(self, *, sha256s: list[str], dataset_ids: list[str]) -> set[str]:
        """Which of these content hashes has a file in any of these datasets."""

    @abstractmethod
    async def source_facets(self, *, dataset_ids: list[str] | None) -> SourceFacets:
        """Counts of each `source_tags` / `message_states` value over files with searchable text."""

    @abstractmethod
    async def filetype_facets(self, *, dataset_ids: list[str] | None, attachments: bool = False) -> list[FiletypeFacet]:
        """Files per filetype (with its group), most first: searchable files, or email attachments."""

    @abstractmethod
    async def common_folder(self, *, dataset_ids: list[str] | None) -> str:
        """The deepest folder every file sits under: where the collection was loaded from."""

    @abstractmethod
    async def searchable_coverage(self, *, dataset_ids: list[str] | None) -> list[FiletypeCoverage]:
        """Files per filetype group, and how many of them text search can reach."""

    @abstractmethod
    async def folder_summary(self, *, dataset_ids: list[str] | None, path: str, limit: int = 30) -> FolderListing:
        """The folder `path`: its direct subfolders, largest first, and the files directly in it."""

    @abstractmethod
    async def find_files(
        self,
        *,
        dataset_ids: list[str] | None,
        name: str | None = None,
        path_prefix: str | None = None,
        filetype_groups: list[str] | None = None,
        filetypes: list[str] | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 20,
    ) -> PaginatedFileResponse:
        """Files by metadata (`name` anywhere in the filename or folder path), newest first, with the total."""

    @abstractmethod
    async def browse_directory(self, dataset_id: str, req: FileBrowserRequest) -> FileBrowserResponse:
        """One directory's folders and files, or every file in a dataset."""

    @abstractmethod
    async def upsert_file(self, file_data: FileCreate) -> File:
        """Upsert a file.

        Returns:
            The upserted File object.
        """

    @abstractmethod
    async def tag_files(
        self,
        *,
        file_ids: list[str],
        tag: str,
        label: ModelTagType | None,
        source: TagSource,
    ) -> None:
        """Label the files' content positive / negative for `tag` (None clears it); every copy of the bytes follows."""

    @abstractmethod
    async def set_tags(self, *, file_id: str, tags: list[str], user_id: str) -> File | None:
        """Make the file content's positive tags exactly `tags`, as `user_id` (every copy follows)."""

    @abstractmethod
    async def toggle_tag(self, *, file_id: str, tag: str, tag_type: ModelTagType, user_id: str) -> File | None:
        """Toggle a user's label on one file's content: set it, or clear it if that label is already there."""

    @abstractmethod
    async def set_filetype(self, *, sha256: str, filetype: str, filetype_group: str, mime_type: str) -> list[str]:
        """Correct the filetype of every copy of this content; returns the corrected file ids."""

    @abstractmethod
    async def get_text_sizes(self, dataset_id: str) -> dict[str, TextSize]:
        """How much extracted text each filetype holds so far."""

    @abstractmethod
    async def get_ocr_pages(
        self, dataset_id: str, *, files: FiletypeSelection | None = None, read_before: FiletypeSelection | None = None
    ) -> OcrPages:
        """What OCR has to read, from the scanned pages text extraction recorded and the dataset's images.

        Args:
            dataset_id: The dataset.
            files: The files OCR is set to read (every PDF and image when omitted).
            read_before: The files its earlier runs were set to read (all of them when omitted).
        """

    @abstractmethod
    async def count_candidates(
        self,
        dataset_id: str,
        *,
        min_scores: Mapping[str, float],
        files: Mapping[EnrichmentType, FiletypeSelection] | None = None,
        is_ocr_left: bool = True,
    ) -> CandidateCounts:
        """How many files look like what OCR, identity documents and emblems read, by the scores saved so far.

        Args:
            dataset_id: The dataset.
            min_scores: The score an image needs, per tag (`candidate_scores`).
            files: The files each of those steps is set to read (every PDF and image when omitted).
            is_ocr_left: OCR still has pages to read, and the text it adds may hold more identity documents.
        """

    @abstractmethod
    async def get_dataset_inventory(self, dataset_id: str) -> dict:
        """Get a complete breakdown of the dataset by group and type."""
