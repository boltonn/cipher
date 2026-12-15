"""How nearest-neighbour searches trade speed for recall, on every backend (`DATASTORE__VECTORS__*`).

Every vector index is quantized: Elasticsearch BBQ, Postgres `binary_quantize` HNSW. A search ranks the
`window` nearest neighbours: it pulls `wanted x oversample` candidates from the small quantized index,
then re-ranks only those on the full float vectors. A larger oversample finds more of the true nearest
neighbours (recall) and takes longer. Measured on the dev data (recall@25 vs exact search):

- Postgres sign-bit codes: images 0.88 at 4x, 0.985 at 20x; faces 1.0 at 20x. Chunks (1.2M, 2026-12-15,
  against a 20k-candidate re-rank): 4x keeps 0.98 of the top 10 and 0.983 of the 500-chunk pool in
  70 ms; 10x keeps 0.99 / 0.999 in 226 ms. Past ~2,000 candidates the HNSW walk slows sharply.
- Elasticsearch BBQ codes are finer, so its rescore oversample is smaller.
"""

from functools import cache

from pydantic import BaseModel, Field


class VectorSearchConfig(BaseModel):
    """Nearest-neighbour search settings: a `vectors` field on `DatastoreConfig`."""

    window: int = Field(default=1000, ge=10, le=10_000, description="Neighbours a similarity search ranks")
    image_oversample: int = Field(default=20, ge=1, description="Postgres: candidates per wanted image")
    face_oversample: int = Field(default=20, ge=1, description="Postgres: candidates per wanted face")
    chunk_oversample: int = Field(default=4, ge=1, description="Postgres: candidates per wanted text chunk")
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
