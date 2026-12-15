"""FastAPI lifespan and request dependencies for the Elasticsearch datastore."""

from collections.abc import AsyncGenerator
from typing import Annotated

from elasticsearch import AsyncElasticsearch
from fastapi import Depends, HTTPException

from cipher.api.settings import Settings
from cipher.datastores.elasticsearch.client import get_async_client
from cipher.datastores.elasticsearch.repositories.message import (
    ElasticsearchMessageRepository,
)
from cipher.datastores.registry import REPOSITORIES, Backend
from cipher.schemas._base.exceptions import ConfigurationError
from cipher.schemas.content.message import Message

settings = Settings()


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


async def get_message_repository(client: ElasticsearchClientDep) -> ElasticsearchMessageRepository:
    """Dependency injector for ElasticsearchMessageRepository."""
    if client is None:
        raise HTTPException(
            status_code=503, detail="Elasticsearch is not configured: no DATASTORE__* repository uses it."
        )
    return ElasticsearchMessageRepository(client=client)


MessageDatastoreDep = Annotated[ElasticsearchMessageRepository, Depends(get_message_repository)]


__all__ = [
    "Message",
    "elasticsearch_client",
    "ElasticsearchClientDep",
    "get_message_repository",
    "MessageDatastoreDep",
]
