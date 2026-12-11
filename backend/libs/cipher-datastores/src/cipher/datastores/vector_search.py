"""How nearest-neighbour searches trade speed for recall, on every backend (`DATASTORE__VECTORS__*`).

Every vector index is quantized: Elasticsearch BBQ, Postgres `binary_quantize` HNSW. A search ranks the
`window` nearest neighbours: it pulls `wanted x oversample` candidates from the small quantized index,
then re-ranks only those on the full float vectors. A larger oversample finds more of the true nearest
neighbours (recall) and takes longer. Measured on the dev data (recall@25 vs exact search):

- Postgres sign-bit codes: images 0.88 at 4x, 0.985 at 20x; faces 1.0 at 20x; chunks 0.963 at 4x,
  0.996 at 10x (recall@200, 78 ms).
- Elasticsearch BBQ codes are finer, so its rescore oversample is smaller.
"""

from functools import cache

from pydantic import BaseModel, Field


class VectorSearchConfig(BaseModel):
    """Nearest-neighbour search settings: a `vectors` field on `DatastoreConfig`."""

    window: int = Field(default=1000, ge=10, le=10_000, description="Neighbours a similarity search ranks")
    image_oversample: int = Field(default=20, ge=1, description="Postgres: candidates per wanted image")
    face_oversample: int = Field(default=20, ge=1, description="Postgres: candidates per wanted face")
    chunk_oversample: int = Field(default=10, ge=1, description="Postgres: candidates per wanted text chunk")
    rescore_oversample: float = Field(
        default=3.0, ge=1, description="Elasticsearch: BBQ candidates per wanted hit, rescored on float vectors"
    )


@cache
def vector_search() -> VectorSearchConfig:
    """The configured settings, read once from `DATASTORE__VECTORS__*` (environment or `.env`)."""
    from pydantic_settings import BaseSettings, SettingsConfigDict

    from cipher.datastores.registry import DatastoreConfig

    class _Settings(BaseSettings):
        model_config = SettingsConfigDict(env_file=".env", env_nested_delimiter="__", extra="ignore")
        datastore: DatastoreConfig = Field(default_factory=DatastoreConfig)

    return _Settings().datastore.vectors
