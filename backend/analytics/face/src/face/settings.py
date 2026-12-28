from pathlib import Path

from pydantic import Field
from pydantic_settings import SettingsConfigDict

from cipher.schemas._base.common import ModelDevice
from cipher.utils.fastapi.settings import BaseServiceSettings
from cipher.utils.models import ModelFile, required_model_path


class Settings(BaseServiceSettings):
    """Face service settings model."""

    model_dir: Path = Field(
        default_factory=lambda: required_model_path(ModelFile.FACE),
        description="InsightFace folder (holds `models/buffalo_l`)",
        alias="FACE_MODEL_DIR",
    )
    model_device: ModelDevice | None = Field(
        default=None, description="Device to use for the model", alias="FACE_MODEL_DEVICE"
    )

    model_config = SettingsConfigDict(env_file=".env", protected_namespaces=())
