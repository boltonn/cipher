"""Face reads and writes the API uses, independent of the backend that stores them.

See docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas._base.common import UriResponse
from cipher.schemas.identity.face import (
    DEFAULT_FACE_SIMILARITY,
    BaseFaceSearchParameters,
    Face,
    FaceAssignment,
    FaceAssignmentMethod,
    FaceCreate,
    FaceIdKnnSearchRequest,
    FacePublic,
    FaceRepresentativeSuggestions,
    FaceRepresentativeUpdate,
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

    @abstractmethod
    async def add_face(self, face: FaceCreate) -> Face:
        """Add a single detected face (in its image's datasets)."""

    @abstractmethod
    async def assign_person(
        self, face_id: str, assignment: FaceAssignment, *, reviewed_by: str | None = None
    ) -> Face | None:
        """Link (or unlink) a face to a person.

        Reassigning always clears representative/primary status, since
        that curation is specific to the previously assigned person and
        must be re-applied deliberately via `set_representative`. A manual
        change is kept as `face_match` decisions (see `_record_assignment_decision`).
        """

    @abstractmethod
    async def image_ids_for_person(self, person_id: str) -> list[str]:
        """Distinct source-image ids of every face assigned to a person."""

    @abstractmethod
    async def set_representative(self, face_id: str, data: FaceRepresentativeUpdate) -> Face | None:
        """Mark or unmark a face as representative (or primary) for its person.

        A face must already be assigned to a person. Setting `is_primary`
        clears any other primary face for that person first, since only
        one face per person may be primary. Newly marking a face
        representative is capped at `MAX_REPRESENTATIVE_FACES_PER_PERSON`
        per person.
        """

    @abstractmethod
    async def reject_faces(self, face_ids: list[str], *, reviewed_by: str | None = None) -> int:
        """Mark faces not-a-face by hand: unassigns them and rejects their pending matches."""

    @abstractmethod
    async def unreject_faces(self, face_ids: list[str], *, min_similarity: float = DEFAULT_FACE_SIMILARITY) -> int:
        """Clear not-a-face on these faces, then release auto-rejections nothing supports any more."""

    @abstractmethod
    async def auto_reject_similar(
        self,
        *,
        exemplar_ids: list[str] | None = None,
        image_ids: list[str] | None = None,
        min_similarity: float = DEFAULT_FACE_SIMILARITY,
    ) -> list[str]:
        """Auto-reject unassigned faces within `min_similarity` of a manually rejected face.

        `image_ids` checks just the faces in those images against every exemplar
        (brute force -- new detections vs. a small exemplar set). Otherwise each
        exemplar (`exemplar_ids`, or all of them) walks the HNSW index for its
        neighbours. Never touches assigned or already-rejected faces. Returns
        the ids of the faces rejected.
        """

    @abstractmethod
    async def delete_face(self, face_id: str) -> bool:
        """Delete a face by ID."""

    @abstractmethod
    async def suggest_representatives(self, person_id: str) -> FaceRepresentativeSuggestions:
        """Varied verified faces to offer as reference photos, and a better primary when there is one.

        The primary suggestion is the most typical verified face, offered only when it sits at
        least `PRIMARY_SUGGESTION_MARGIN` closer to the average than the current primary does.
        """

    @abstractmethod
    async def potential_matches_for_person(
        self,
        person_id: str,
        *,
        min_similarity: float = DEFAULT_FACE_SIMILARITY,
        limit: int = 10_000,
        dataset_id: str | None = None,
    ) -> list[tuple[str, float]]:
        """Unassigned faces close to any of the person's `match_anchors`, best score per face, best first."""
