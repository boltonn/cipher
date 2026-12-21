"""Per-dataset partial vector indexes, kept in step by the steps that write embeddings."""

from sqlalchemy.ext.asyncio import AsyncEngine

from cipher.datastores.postgres.vector_indexes import sync_vector_indexes
from cipher.datastores.registry import Backend
from cipher.orchestration.settings import settings

# vector table -> the repository whose backend serves its search
VECTOR_REPOSITORIES = {"chunk": "chunk_retrieval", "image": "image"}


async def sync_search_vector_indexes(
    engine: AsyncEngine, *, table: str, dataset_id: str | None = None, dry_run: bool = False
) -> dict[str, list[str]] | str:
    """`sync_vector_indexes` for `table` (one dataset, or all), skipped when Elasticsearch serves its search."""
    if settings.datastore.backend_for(VECTOR_REPOSITORIES[table]) == Backend.ELASTICSEARCH:
        return "skipped: served by Elasticsearch"
    return await sync_vector_indexes(engine, table=table, dataset_id=dataset_id, dry_run=dry_run)
