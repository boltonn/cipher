"""Find license plates on vehicles in a photo.

Cheapest check first: a COCO vehicle detector is the gate; the plate detector runs inside each vehicle
crop, and a plate must sit in the vehicle's lower part and be plate-shaped before it is read. With no
vehicle in frame, only a close-up (a plate filling a large share of the photo) is read, and only as a
suggestion. Reads below `confident` are suggestions too.
"""

from dataclasses import dataclass

import numpy as np
from fast_plate_ocr import LicensePlateRecognizer
from loguru import logger
from open_image_models.detection.core.yolo_v9.inference import YoloV9Detector
from PIL import Image

from pyalpr.filters import VEHICLE_CLASSES, Box, close_up, plate_on_vehicle, plate_shape, text_confidence
from pyalpr.settings import AlprSettings


@dataclass(frozen=True, slots=True)
class PlateRead:
    """One plate read in one photo; boxes are in the photo's pixels."""

    text: str
    confidence: float
    """Mean character confidence of `text`."""
    is_confident: bool
    region: str | None
    plate_box: Box
    plate_score: float
    vehicle_box: Box | None
    """None for a close-up (no whole vehicle in frame)."""
    vehicle_class: str | None
    vehicle_score: float | None


class PlateFinder:
    """Loads the three models once; `find` reads one RGB photo."""

    def __init__(self, settings: AlprSettings | None = None):
        from ultralytics import YOLO

        self.settings = settings or AlprSettings()
        s = self.settings
        providers = ["CPUExecutionProvider"] if s.device == "cpu" else ["CUDAExecutionProvider", "CPUExecutionProvider"]
        folder = s.model_dir.expanduser()
        self.vehicles = YOLO(str(folder / s.vehicle_model))
        self.plates = YoloV9Detector(
            str(folder / s.plate_detector),
            class_labels=["License Plate"],
            conf_thresh=s.plate_confidence,
            providers=providers,
        )
        self.ocr = LicensePlateRecognizer(
            onnx_model_path=str(folder / s.plate_ocr),
            plate_config_path=str(folder / s.plate_ocr_config),
            providers=providers,
        )
        logger.info(f"pyalpr models loaded on {s.device}")

    def find(self, image: Image.Image) -> list[PlateRead]:
        """Plates on vehicles in `image`, best read per vehicle."""
        s = self.settings
        rgb = np.asarray(image.convert("RGB"))
        result = self.vehicles.predict(
            rgb, conf=s.vehicle_confidence, classes=list(VEHICLE_CLASSES), device=s.device, verbose=False
        )[0]
        reads = []
        for xyxy, cls, score in zip(
            result.boxes.xyxy.tolist(), result.boxes.cls.tolist(), result.boxes.conf.tolist(), strict=True
        ):
            vehicle = Box(*xyxy)
            read = self._read_vehicle(rgb, vehicle)
            if read is not None:
                reads.append(
                    PlateRead(**read, vehicle_box=vehicle, vehicle_class=VEHICLE_CLASSES[int(cls)], vehicle_score=score)
                )
        if not len(result.boxes):
            read = self._read_close_up(rgb)
            if read is not None:
                reads.append(PlateRead(**read, vehicle_box=None, vehicle_class=None, vehicle_score=None))
        return reads

    def _read_close_up(self, rgb: np.ndarray) -> dict | None:
        """No vehicle in frame: read a plate only if it fills a large share of the photo, never as confident."""
        s = self.settings
        height, width = rgb.shape[:2]
        read = self._read_region(rgb, Box(0, 0, width, height), on_vehicle=False)
        if read is None or not close_up(read["plate_box"], image_width=width, fraction=s.close_up_fraction):
            return None
        return {**read, "is_confident": False}

    def _read_vehicle(self, rgb: np.ndarray, vehicle: Box) -> dict | None:
        return self._read_region(rgb, vehicle, on_vehicle=True)

    def _read_region(self, rgb: np.ndarray, vehicle: Box, *, on_vehicle: bool) -> dict | None:
        """Best plate-shaped detection inside `vehicle` (on its lower part when `on_vehicle`), read by the OCR."""
        s = self.settings
        vx1, vy1 = int(max(vehicle.x1, 0)), int(max(vehicle.y1, 0))
        crop = rgb[vy1 : int(vehicle.y2), vx1 : int(vehicle.x2)]
        if crop.size == 0:
            return None
        candidates = self.plates.predict(np.ascontiguousarray(crop[:, :, ::-1]))
        best = None
        for candidate in candidates:
            b = candidate.bounding_box
            plate = Box(b.x1 + vx1, b.y1 + vy1, b.x2 + vx1, b.y2 + vy1)
            if on_vehicle and not plate_on_vehicle(plate, vehicle, lower_fraction=s.lower_fraction):
                continue
            if not plate_shape(plate, min_width=s.min_plate_width, min_aspect=s.min_aspect, max_aspect=s.max_aspect):
                continue
            if best is None or candidate.confidence > best[1]:
                best = (plate, float(candidate.confidence))
        if best is None:
            return None
        plate, plate_score = best
        pad_x, pad_y = round(plate.width * 0.08), round(plate.height * 0.15)
        plate_crop = rgb[
            max(int(plate.y1) - pad_y, 0) : int(plate.y2) + pad_y, max(int(plate.x1) - pad_x, 0) : int(plate.x2) + pad_x
        ]
        text, probabilities, region = self._ocr(plate_crop)
        if not text:
            return None
        confidence = text_confidence(probabilities)
        return {
            "text": text,
            "confidence": confidence,
            "is_confident": confidence >= s.confident,
            "region": region,
            "plate_box": plate,
            "plate_score": plate_score,
        }

    def _ocr(self, crop: np.ndarray) -> tuple[str, list[float], str | None]:
        """Plate text, the top probability of each character kept, and the predicted region if any."""
        prediction = self.ocr.run(crop, return_confidence=True)[0]
        pad = self.ocr.config.pad_char
        text = prediction.plate.replace(pad, "")
        probabilities = [float(p) for p in np.asarray(prediction.char_probs).ravel()[: len(text)]]
        region = getattr(prediction, "region", None)
        return text, probabilities, None if region in (None, "Unknown") else region
