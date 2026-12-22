"""Face reads the API serves, independent of the backend that stores them.

Writes and processing (detection, assignment, rejection, clustering) stay on the Postgres class.
See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas._base.common import UriResponse
from cipher.schemas.identity.face import (
    BaseFaceSearchParameters,
    Face,
    FaceAssignmentMethod,
    FaceIdKnnSearchRequest,
    FacePublic,
    FaceSimilaritySearchRequest,
    FaceStatus,
    PaginatedFaceSimilarityResponse,
    PaginatedFacesResponse,
)


def face_public(
    face: Face,
    *,
    uri: str,
    person_name: str | None,
    candidate_person_id: str | None,
    candidate_person_name: str | None,
) -> FacePublic:
    """A face as listed: its image's uri, the assigned person's name and its best pending candidate.

    Verified means an analyst put the face on its person (assigned it or confirmed a match); a person
    the machine assigned or proposed is only matched, whether or not the person is verified.
    """
    if face.date_rejected:
        status = FaceStatus.REJECTED
    elif face.person_id and face.assignment_method == FaceAssignmentMethod.MANUAL:
        status = FaceStatus.VERIFIED
    elif face.person_id or candidate_person_id:
        status = FaceStatus.MATCHED
    else:
        status = FaceStatus.UNMATCHED
    return FacePublic.model_validate(
        {
            **face.model_dump(exclude={"embedding"}),
            "uri": uri,
            "status": status,
            "person_name": person_name if face.person_id else None,
            "candidate_person_id": candidate_person_id if not face.person_id else None,
            "candidate_person_name": candidate_person_name if not face.person_id else None,
        }
    )


class FaceRepository(ABC):
    """Face lookups, filtered browsing and similarity search."""

    @abstractmethod
    async def get_face_by_id(self, face_id: str) -> Face | None:
        """A face by id, embedding included."""

    @abstractmethod
    async def get_face_uri(self, face_id: str) -> UriResponse | None:
        """Where to download the image the face was found in."""

    @abstractmethod
    async def get_image_ids(self, face_ids: list[str]) -> list[str]:
        """The distinct images (sha256) these faces were found in."""

    @abstractmethod
    async def get_representative_faces(self, person_id: str) -> list[FacePublic]:
        """A person's representative faces, primary first."""

    @abstractmethod
    async def avatar_face_ids(self, person_ids: list[str]) -> dict[str, str]:
        """`{person id: face id}`: each person's avatar -- the primary reference face, else their best reference face."""

    @abstractmethod
    async def search_faces(self, request: BaseFaceSearchParameters) -> PaginatedFacesResponse:
        """Faces by filters, sorted and paginated."""

    @abstractmethod
    async def search_similar_faces(
        self, request: FaceSimilaritySearchRequest | FaceIdKnnSearchRequest
    ) -> PaginatedFaceSimilarityResponse:
        """Faces by inner-product similarity to an embedding or to another face, with the same filters."""
