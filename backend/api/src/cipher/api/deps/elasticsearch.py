"""FastAPI lifespan and request dependencies for the Elasticsearch datastore."""

from collections.abc import AsyncGenerator
from typing import Annotated

from elasticsearch import AsyncElasticsearch
from fastapi import Depends

from cipher.api.settings import settings
from cipher.datastores.elasticsearch.client import get_async_client
from cipher.datastores.registry import REPOSITORIES, Backend
from cipher.schemas._base.exceptions import ConfigurationError


async def elasticsearch_client() -> AsyncGenerator[AsyncElasticsearch | None]:
    """Lifespan dependency: one shared Elasticsearch client, opened only when `DATASTORE__*` puts a repository on it.

    All requests share the client's connection pool. With every repository on Postgres, Elasticsearch
    is never contacted and the client is None.
    """
    if not any(settings.datastore.backend_for(name) == Backend.ELASTICSEARCH for name in REPOSITORIES):
        yield None
        return
    if settings.elasticsearch is None:
        raise ConfigurationError("DATASTORE__* uses elasticsearch: set ELASTICSEARCH__HOST (and port/credentials)")
    async with get_async_client(config=settings.elasticsearch) as client:
        yield client


ElasticsearchClientDep = Annotated[AsyncElasticsearch | None, Depends(elasticsearch_client, scope="lifespan")]


__all__ = [
    "elasticsearch_client",
    "ElasticsearchClientDep",
]
