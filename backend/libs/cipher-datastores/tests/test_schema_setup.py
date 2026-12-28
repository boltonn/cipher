"""Servers starting together set the database up one after another."""

import asyncio

from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

import cipher.datastores.postgres.tables  # noqa: F401 -- registers every table
from cipher.datastores.postgres.session import get_async_engine
from cipher.datastores.postgres.tables.base import Base
from cipher.datastores.postgres.testing import _Settings
from cipher.datastores.postgres.utils import wait_for_schema_setup

SERVERS = 4


async def test_servers_starting_together_dont_clash():
    """Each does what an API start does, and commits: undone, the function updates wouldn't clash."""
    engine = create_async_engine(get_async_engine(_Settings().postgres).url, poolclass=NullPool)

    async def start() -> None:
        async with engine.begin() as connection:
            await wait_for_schema_setup(connection)
            await connection.run_sync(Base.metadata.create_all)

    await asyncio.gather(*(start() for _ in range(SERVERS)))
    await engine.dispose()
