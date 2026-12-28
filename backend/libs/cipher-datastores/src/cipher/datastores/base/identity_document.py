"""Identity documents read from images, and their corrections.

Independent of the backend that stores them. See docs/datastores.md.
"""

from abc import ABC, abstractmethod
from typing import NamedTuple

from cipher.schemas.identity.identity_document import (
    DocumentConflict,
    IdentityDocument,
    IdentityDocumentCorrection,
    IdentityDocumentListParams,
    IdentityDocumentPage,
    IdentityDocumentPublic,
    MrzCheckResult,
)


class Portrait(NamedTuple):
    """A document's portrait landmarks and the size of the image they are on."""

    landmarks: list
    width: int
    height: int


class IdentityDocumentRepository(ABC):
    """Identity documents read from images, and their corrections."""

    @abstractmethod
    async def get(self, document_id: str) -> IdentityDocument | None:
        """One document by id."""

    @abstractmethod
    async def list_documents(self, params: IdentityDocumentListParams) -> IdentityDocumentPage:
        """Documents matching the filters with a file holding each and the person it names, newest first."""

    @abstractmethod
    async def conflicts(self, *, dataset_ids: list[str] | None, person_id: str | None = None) -> list[DocumentConflict]:
        """People whose documents disagree on a CONFLICT_FIELD, those whose portraits show one face first.

        Specimens and rejected documents don't count. A correction that makes the documents agree, or a value stored on
        the person (the analyst's choice), settles the field; the person drops off once every field is settled.
        """

    @abstractmethod
    async def get_public(self, document_id: str) -> IdentityDocumentPublic | None:
        """One document as the review list shows it."""

    @abstractmethod
    async def portrait(self, document: IdentityDocument) -> Portrait | None:
        """Where the portrait's eyes, nose and mouth are on an image document; None for a PDF page or no portrait."""

    @abstractmethod
    async def correct(self, document_id: str, correction: IdentityDocumentCorrection, *, user_id: str) -> None:
        """Apply an analyst's edits; each edited or boxed field becomes `source: user` and the row is never re-read.

        A corrected value keeps the box it was read from unless a new one is drawn.
        """

    @abstractmethod
    async def apply_mrz_check(self, document_id: str, checked: MrzCheckResult, *, replace_mrz: bool) -> None:
        """Store a re-checked MRZ (`replace_mrz`) and each field's result against its check digit."""

    @abstractmethod
    async def set_rejected(self, document_id: str, *, user_id: str | None) -> None:
        """Mark as not an identity document (`user_id` given) or restore it (None)."""
