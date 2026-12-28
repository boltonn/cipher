"""Model files (`PLATE_MODEL_DIR`) and thresholds (`PYALPR__*`), from the environment; nothing is downloaded."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from cipher.utils.models import ModelFile, required_model_path


class AlprSettings(BaseSettings):
    """Where the three models live and how strict each filter is."""

    model_config = SettingsConfigDict(env_prefix="PYALPR__", env_file=".env", extra="ignore", protected_namespaces=())

    model_dir: Path = Field(
        default_factory=lambda: required_model_path(ModelFile.PLATES),
        alias="PLATE_MODEL_DIR",
        description="Folder holding the four files below",
    )
    vehicle_model: str = Field(default="yolo26s.pt", description="Ultralytics COCO detector")
    plate_detector: str = Field(default="yolo-v9-t-384-license-plates-end2end.onnx")
    plate_ocr: str = Field(default="cct_s_v2_global.onnx")
    plate_ocr_config: str = Field(default="cct_s_v2_global_plate_config.yaml")
    device: str = Field(default="cpu", description="`cpu` or a CUDA index such as `0`")

    vehicle_confidence: float = Field(default=0.35, description="Minimum vehicle detector score (the gate)")
    plate_confidence: float = Field(default=0.4, description="Minimum plate detector score")
    min_plate_width: int = Field(default=16, description="Plates narrower than this (pixels) are too small to read")
    min_aspect: float = Field(default=1.3, description="Plate width / height, lower bound (square US/moto plates ~1.5)")
    max_aspect: float = Field(default=6.5, description="Plate width / height, upper bound (long EU plates ~4.7)")
    lower_fraction: float = Field(
        default=0.35, description="The plate's centre must sit in the lower part of the vehicle box below this fraction"
    )
    close_up_fraction: float = Field(
        default=0.2,
        description="With no vehicle found, a plate at least this share of the photo's width is a close-up; "
        "its read is only ever a suggestion",
    )
    confident: float = Field(
        default=0.85, description="Mean character confidence at or above which a read becomes a selector"
    )
