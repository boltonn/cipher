"""FastAPI lifespan and dependencies for the Elasticsearch datastore."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from loguru import logger

from cipher.api.settings import Settings
from cipher.datastores.elasticsearch.client import get_async_client
from cipher.datastores.elasticsearch.repositories.message import (
    ElasticsearchMessageRepository,
)
from cipher.datastores.registry import REPOSITORIES, Backend
from cipher.schemas._base.exceptions import ConfigurationError
from cipher.schemas.content.message import Message

settings = Settings()


@asynccontextmanager
async def elasticsearch_lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Open one shared Elasticsearch client on `app.state` -- only when `DATASTORE__*` puts a repository on it.

    All requests share the client's connection pool. With every repository on Postgres, Elasticsearch
    is never contacted and `app.state.es_client` is None.
    """
    if not any(settings.datastore.backend_for(name) == Backend.ELASTICSEARCH for name in REPOSITORIES):
        app.state.es_client = None
        yield
        return
    if settings.elasticsearch is None:
        raise ConfigurationError("DATASTORE__* uses elasticsearch: set ELASTICSEARCH__HOST (and port/credentials)")
    async with get_async_client(config=settings.elasticsearch) as client:
        app.state.es_client = client
        yield


async def get_message_repository(
    request: Request,
) -> AsyncGenerator[ElasticsearchMessageRepository, None]:
    """Dependency injector for ElasticsearchMessageRepository."""
    try:
        yield ElasticsearchMessageRepository(client=request.app.state.es_client)
    except AttributeError as exc:
        logger.exception(exc)
        raise HTTPException(
            status_code=503,
            detail="Elasticsearch client not initialized — is the lifespan registered?",
        ) from exc


MessageDatastoreDep = Annotated[ElasticsearchMessageRepository, Depends(get_message_repository)]


__all__ = [
    "Message",
    "elasticsearch_lifespan",
    "get_message_repository",
    "MessageDatastoreDep",
]
