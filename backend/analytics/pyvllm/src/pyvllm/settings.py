"""pyvllm settings, read from the environment and `.env`."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class _ModelRoot(BaseSettings):
    """This package has its own venv, without `cipher.utils.models`."""

    model_dir: Path | None = Field(default=None, alias="MODEL_DIR", description="The folder holding every model")
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)


def _default_model_dir() -> Path | None:
    root = _ModelRoot().model_dir
    return root.expanduser() / "gemma-4-E4B-it" if root else None


class Settings(BaseSettings):
    """Where the models are, which GPU each runs on, and the key they share with their clients."""

    api_key: str | None = Field(
        default=None, alias="VLLM_API_KEY", description="Bearer key every served model requires (none: open)"
    )
    model_dir: Path | None = Field(
        default_factory=_default_model_dir,
        alias="PYVLLM_MODEL_DIR",
        description="Gemma 4 weights, served as both `llm` and `translate`",
    )
    host: str | None = Field(
        default=None, alias="PYVLLM_HOST", description="Address the models listen on (none: every network interface)"
    )
    llm_gpu: int = Field(default=1, ge=0, alias="PYVLLM_LLM_GPU", description="GPU index `llm` runs on")
    translate_gpu: int = Field(
        default=0, ge=0, alias="PYVLLM_TRANSLATE_GPU", description="GPU index `translate` runs on"
    )
    gpu_memory: float = Field(
        default=0.9, gt=0, le=1, alias="PYVLLM_GPU_MEMORY", description="Share of its GPU's memory a model may claim"
    )
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    @property
    def auth_headers(self) -> dict[str, str]:
        """`Authorization` header for a request to a served model, empty when no key is set."""
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}


settings = Settings()
