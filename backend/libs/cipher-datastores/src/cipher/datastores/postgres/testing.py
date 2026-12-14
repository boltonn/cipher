"""A session on the dev Postgres (`POSTGRES__*` in `.env`, like the API) whose writes are all rolled back, for tests."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.config import PostgresConfig
from cipher.datastores.postgres.session import get_async_engine


class _Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_nested_delimiter="__", extra="ignore")
    postgres: PostgresConfig


@asynccontextmanager
async def rolled_back_session() -> AsyncIterator[AsyncSession]:
    """Commits inside become savepoints; the outer transaction is rolled back at the end."""
    engine = get_async_engine(_Settings().postgres)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        async with AsyncSession(bind=connection, join_transaction_mode="create_savepoint") as session:
            yield session
        await transaction.rollback()
    await engine.dispose()
