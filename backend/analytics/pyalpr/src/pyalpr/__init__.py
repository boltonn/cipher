"""License plates on vehicles in photos."""

from pyalpr.filters import VEHICLE_CLASSES, Box, plate_on_vehicle, plate_shape, text_confidence
from pyalpr.settings import AlprSettings

__all__ = ["VEHICLE_CLASSES", "AlprSettings", "Box", "plate_on_vehicle", "plate_shape", "text_confidence"]
