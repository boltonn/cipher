from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field
from pydantic_settings import SettingsConfigDict

from cipher.datastores.elasticsearch.config import ElasticsearchConfig
from cipher.datastores.neo4j.config import Neo4jConfig
from cipher.datastores.postgres.config import PostgresConfig
from cipher.datastores.registry import DatastoreConfig
from cipher.schemas._base.common import ModelDevice
from cipher.schemas.interaction.llm import LLMSettings
from cipher.utils.fastapi.settings import BaseServiceSettings
from cipher.utils.retrieval import RetrievalConfig, TextRanker
from cipher.utils.search import SearchConfig

__all__ = ["Settings", "DevelopmentMode", "RetrievalConfig", "TextRanker"]


class DevelopmentMode(StrEnum):
    DEV = "development"
    PROD = "production"


class GithubConfig(BaseModel):
    """GitHub integration for filing dataset requests as issues.

    Populated from ``GITHUB__*`` env vars (nested delimiter is ``__``).
    Left unset, the dataset-request endpoints report themselves unconfigured.
    """

    repo: str = Field(..., description="owner/repo that receives dataset-request issues")
    token: str = Field(..., description="GitHub token with issues:write on the repo")
    api_base: str = Field("https://api.github.com", description="GitHub REST API base URL")
    labels: list[str] = Field(
        default_factory=lambda: ["dataset-request"],
        description="Labels applied to every dataset-request issue",
    )
    issue_type: str | None = Field(None, description="GitHub issue type name, if the org has issue types enabled")


class Settings(BaseServiceSettings):
    """Cipher service settings model."""

    github: GithubConfig | None = Field(None, description="GitHub integration for dataset requests")

    llm: LLMSettings = Field(
        default_factory=LLMSettings, description="Chat agent model configuration (LLM__* env vars)"
    )

    llm_shares_gpu: bool = Field(
        default=False,
        alias="LLM_SHARES_GPU",
        description="The local LLM is on the pipeline's only GPU: users turn it on and off, and it is off while "
        "steps run (set the same for `cipher worker`)",
    )

    elasticsearch: ElasticsearchConfig | None = Field(None, description="Elasticsearch configuration object")
    postgres: PostgresConfig | None = Field(None, description="Postgres configuration object")
    neo4j: Neo4jConfig | None = Field(None, description="Neo4j connection, for repositories DATASTORE__* puts on neo4j")
    datastore: DatastoreConfig = Field(
        default_factory=DatastoreConfig, description="Backend serving each repository's reads (DATASTORE__*)"
    )
    retrieval: RetrievalConfig = Field(
        default_factory=RetrievalConfig, description="Chunk-search tuning (RETRIEVAL__*)"
    )
    search: SearchConfig = Field(default_factory=SearchConfig, description="Global search (SEARCH__* env vars)")
    mode: DevelopmentMode = Field(DevelopmentMode.DEV, description="Development mode")
    access_cache_seconds: float = Field(
        30, description="How long a user and their dataset memberships are cached per process (0 disables)"
    )
    file_presign_seconds: int = Field(
        default=0,
        description=(
            "When > 0, GET /files/{id}/view redirects S3 files to a presigned url of this lifetime so the "
            "browser reads the bucket directly (bucket CORS must allow Range); 0 streams through the API"
        ),
    )
    person_reference_dir: Path = Field(
        ...,
        description="Local directory where uploaded person reference photos are stored",
        alias="PERSON_REFERENCE_DIR",
    )
    translation_cache_uri: str = Field(
        default=str(Path.home() / ".cache" / "cipher" / "translations"),
        description="Folder or bucket prefix (s3://...) where translated files are kept once built",
        alias="TRANSLATION_CACHE_URI",
    )

    uploads_uri: str = Field(
        default="~/data/cipher/uploads",
        description="Folder or bucket prefix (s3://...) where files uploaded as a new dataset are stored, one "
        "folder per dataset; workers stage from there, so it must be one they can read",
        alias="UPLOADS_URI",
    )
    search_model_device: ModelDevice = Field(
        default=ModelDevice.CPU,
        description="Where the API's text and image search models run; the pipeline has its own "
        "TEXT_EMBEDDING_MODEL_DEVICE / IMAGE_EMBEDDING_MODEL_DEVICE",
        alias="SEARCH_MODEL_DEVICE",
    )
    drives_dir: Path | None = Field(
        default=None,
        description="Folder data drives are mounted in; setting it turns on the guided start, where an admin "
        "browses it and nothing outside it",
        alias="DRIVES_DIR",
    )
    map_file: Path | None = Field(
        default=None,
        description="A world map (Protomaps `.pmtiles`) served at `/map/world.pmtiles`, for a computer without "
        "internet; the frontend uses it when built with NEXT_PUBLIC_MAP_FILE_URL",
        alias="MAP_FILE",
    )
    max_upload_gib: float = Field(default=5, description="Most GiB one dataset upload may hold", alias="MAX_UPLOAD_GIB")

    model_config = SettingsConfigDict(env_file=".env", extra="allow")


settings = Settings()
"""The API's settings, read once from the environment and `.env`; import this, never build another."""
