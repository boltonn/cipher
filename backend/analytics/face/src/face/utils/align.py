import math
from collections.abc import Mapping
from typing import Any


def is_face_backwards(face: Mapping[str, Any]) -> bool:
    """Check if the face is backwards.

    This was added because insightface sometimes detects faces despite it
    being the back of someone's head.
    """
    return (
        face["landmarks"]["lefteye_x"] > face["landmarks"]["righteye_x"]
        or face["landmarks"]["leftmouth_x"] > face["landmarks"]["rightmouth_x"]
    )


def upright_turn(left_eye: tuple[float, float], right_eye: tuple[float, float]) -> int:
    """Counter-clockwise quarter turn (0/90/180/270) that levels the eyes (pixel points), for a face shown sideways."""
    angle = math.degrees(math.atan2(right_eye[1] - left_eye[1], right_eye[0] - left_eye[0]))
    return round(angle / 90) % 4 * 90


def landmarks_turn(landmarks: list[dict], *, width: int, height: int) -> int:
    """`upright_turn` from stored landmarks (normalized `{label, x, y}`); 0 without both eyes."""
    eyes = {landmark["label"]: (landmark["x"] * width, landmark["y"] * height) for landmark in landmarks}
    if "left_eye" not in eyes or "right_eye" not in eyes:
        return 0
    return upright_turn(eyes["left_eye"], eyes["right_eye"])
