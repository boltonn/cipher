from pathlib import Path

from pydantic import Field
from pydantic_settings import SettingsConfigDict

from cipher.schemas._base.common import ModelDevice
from cipher.utils.fastapi.settings import BaseServiceSettings
from cipher.utils.models import ModelFile, required_model_path
from nerd.model import CudaDtype


class Settings(BaseServiceSettings):
    """nerd service settings."""

    model_dir: str = Field(
        default_factory=lambda: str(required_model_path(ModelFile.NERD)),
        description="Local path or HuggingFace id of the token-classification model",
        alias="NERD_MODEL_DIR",
    )
    model_device: ModelDevice | None = Field(
        default=None, description="Device to use for the model", alias="NERD_MODEL_DEVICE"
    )
    model_dtype: CudaDtype = Field(
        default="float16", description="CUDA weight dtype (CPU always runs float32)", alias="NERD_MODEL_DTYPE"
    )
    max_batch_tokens: int = Field(
        default=16384, description="Padded-token budget per packed forward pass", alias="NERD_MAX_BATCH_TOKENS"
    )
    aggregation_strategy: str = Field(
        default="first",
        description="HF pipeline span aggregation: none|simple|first|average|max",
        alias="NERD_AGGREGATION_STRATEGY",
    )

    model_config = SettingsConfigDict(env_file=".env", protected_namespaces=())

    @property
    def resolved_model_dir(self) -> str:
        """Expand a filesystem path; leave a bare HuggingFace id untouched."""
        candidate = Path(self.model_dir).expanduser()
        return str(candidate) if candidate.exists() else self.model_dir
