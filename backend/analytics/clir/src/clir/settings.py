from pathlib import Path

from pydantic import Field
from pydantic_settings import SettingsConfigDict

from cipher.schemas._base.common import ModelDevice
from cipher.utils.fastapi.settings import BaseServiceSettings
from cipher.utils.models import ModelFile, required_model_path


class Settings(BaseServiceSettings):
    """CLIR service settings model."""

    model_dir: Path = Field(
        default_factory=lambda: required_model_path(ModelFile.TEXT_EMBEDDING),
        description="Path to HuggingFace text embedding model directory",
        alias="TEXT_EMBEDDING_MODEL_DIR",
    )
    max_batch_size: int = Field(
        32, description="Most requests per model call", ge=1, alias="TEXT_EMBEDDING_MAX_BATCH_SIZE"
    )
    batch_timeout: float = Field(
        0,
        description="Seconds a request may wait for others to batch with (0: only those already queued)",
        ge=0,
        alias="TEXT_EMBEDDING_BATCH_TIMEOUT",
    )
    model_device: ModelDevice | None = Field(
        None, description="Device to use for the model", alias="TEXT_EMBEDDING_MODEL_DEVICE"
    )

    model_config = SettingsConfigDict(env_file=".env", protected_namespaces=())
