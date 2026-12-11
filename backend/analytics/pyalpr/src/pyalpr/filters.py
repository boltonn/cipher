"""Checks that keep plate detection off signs, posters and screenshots. Pure functions, no models."""

from dataclasses import dataclass

# COCO class ids of the vehicles a plate can be on.
VEHICLE_CLASSES: dict[int, str] = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}


@dataclass(frozen=True, slots=True)
class Box:
    """Pixel box, x1 < x2 and y1 < y2."""

    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def width(self) -> float:
        """Box width in pixels."""
        return self.x2 - self.x1

    @property
    def height(self) -> float:
        """Box height in pixels."""
        return self.y2 - self.y1


def plate_on_vehicle(plate: Box, vehicle: Box, *, lower_fraction: float) -> bool:
    """The plate's centre is inside the vehicle box, in its lower part (plates sit on bumpers, not roofs)."""
    cx, cy = (plate.x1 + plate.x2) / 2, (plate.y1 + plate.y2) / 2
    inside = vehicle.x1 <= cx <= vehicle.x2 and vehicle.y1 <= cy <= vehicle.y2
    return inside and cy >= vehicle.y1 + vehicle.height * lower_fraction


def plate_shape(plate: Box, *, min_width: int, min_aspect: float, max_aspect: float) -> bool:
    """Wide enough to read and shaped like a plate (width / height between the bounds)."""
    if plate.width < min_width or plate.height <= 0:
        return False
    return min_aspect <= plate.width / plate.height <= max_aspect


def text_confidence(char_probabilities: list[float]) -> float:
    """Mean of the per-character top probabilities (0 for an empty read)."""
    return sum(char_probabilities) / len(char_probabilities) if char_probabilities else 0.0


def close_up(plate: Box, *, image_width: int, fraction: float) -> bool:
    """A plate filling a large share of the photo: a close-up of a car's rear, with no whole vehicle in frame."""
    return plate.width >= image_width * fraction
