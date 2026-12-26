"""Where each model is, below the one folder that holds them all (`MODEL_DIR`)."""

from enum import StrEnum
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelFile(StrEnum):
    """Each model's place in `MODEL_DIR`: a folder, or a folder and its one file."""

    TEXT_EMBEDDING = "jina-embeddings-v5-text-small"
    IMAGE_EMBEDDING = "clip-vit-large-patch14"
    IMAGE_HEADS = "image-heads"
    FACE = "insightface"
    NERD = "nerd-canon-v3"
    GLINER = "gliner2.5-multi-v1"
    INDRA_OCR = "indra-ocr"
    EASYOCR = "easyocr"
    LANGUAGE = "fasttext/lid.176.bin"
    LLM = "gemma-4-E4B-it"
    PLATES = "plates"


class _ModelRoot(BaseSettings):
    model_dir: Path | None = Field(default=None, alias="MODEL_DIR")
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True, protected_namespaces=())


def model_root() -> Path | None:
    """`MODEL_DIR`, from the environment or `.env`."""
    root = _ModelRoot().model_dir
    return root.expanduser() if root else None


def model_path(model: ModelFile) -> Path | None:
    """The model's path in `MODEL_DIR`; `None` when that isn't set or doesn't hold the model."""
    root = model_root()
    path = root / model.value if root else None
    return path if path is not None and path.exists() else None


def required_model_path(model: ModelFile) -> Path:
    """The model's path in `MODEL_DIR`, for a service that can't start without it."""
    path = model_path(model)
    if path is None:
        raise ValueError(
            f"No {model.value} model: set MODEL_DIR to the folder holding it (`cipher download-models` fills one), "
            "or set this model's own path"
        )
    return path
