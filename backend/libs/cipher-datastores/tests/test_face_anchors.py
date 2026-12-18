"""Match anchors (average + varied faces) and the verified/matched face status -- pure logic, no DB."""

from datetime import UTC, datetime

import numpy as np

from cipher.datastores.base.face import face_public
from cipher.datastores.face_anchors import average_face, pick_varied_faces
from cipher.schemas.identity.face import Face, FaceAssignmentMethod, FaceStatus


def _unit(*rows: list[float]) -> np.ndarray:
    matrix = np.asarray(rows, dtype=np.float32)
    return matrix / np.linalg.norm(matrix, axis=1, keepdims=True)


def test_average_face_is_unit_length():
    average = average_face(_unit([1, 0, 0], [0, 1, 0]))
    assert np.isclose(np.linalg.norm(average), 1.0)
    assert np.allclose(average, [2**-0.5, 2**-0.5, 0])


def test_typical_face_first_then_the_most_different():
    embeddings = _unit([1, 0.1, 0], [1, 0, 0], [1, -0.1, 0], [0.2, 0, 1])
    picked = pick_varied_faces(embeddings, np.ones(4), count=2, min_quality=0.0)
    assert picked == [1, 3]


def test_low_quality_faces_are_skipped_unless_nothing_clears_the_floor():
    embeddings = _unit([1, 0, 0], [0.9, 0.1, 0], [0, 1, 0])
    assert 0 not in pick_varied_faces(embeddings, np.array([0.1, 0.9, 0.9]), count=3, min_quality=0.5)
    assert len(pick_varied_faces(embeddings, np.array([0.1, 0.1, 0.1]), count=2, min_quality=0.5)) == 2


def test_duplicate_faces_are_never_picked_twice():
    embeddings = _unit([1, 0, 0], [1, 0, 0], [1, 0, 0])
    assert sorted(pick_varied_faces(embeddings, np.ones(3), count=3, min_quality=0.0)) == [0, 1, 2]


def _status(candidate_person_id: str | None = None, **fields) -> FaceStatus:
    face = Face(
        id="face-1",
        image_id="image-1",
        bounding_box={"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.2},
        date_created=datetime(2026, 1, 1, tzinfo=UTC),
        **fields,
    )
    return face_public(
        face, uri="file:///x.jpg", person_name=None, candidate_person_id=candidate_person_id, candidate_person_name=None
    ).status


def test_status_says_who_put_the_face_on_the_person():
    assert _status(person_id="p1", assignment_method=FaceAssignmentMethod.MANUAL) == FaceStatus.VERIFIED
    assert _status(person_id="p1", assignment_method=FaceAssignmentMethod.AUTOMATIC) == FaceStatus.MATCHED
    assert _status(candidate_person_id="p1") == FaceStatus.MATCHED
    assert _status() == FaceStatus.UNMATCHED
