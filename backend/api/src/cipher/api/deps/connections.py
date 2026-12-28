"""The API's connections (Postgres, Elasticsearch, Neo4j), opened once at startup as lifespan dependencies.

Requests reach them through `DatastoresDep`. Each repository dependency gets its own session (`SessionDep`)
whose transactions are limited to the request's datasets (`postgres/scope.py`) and, when some repository
reads Elasticsearch, whose commits re-project what they wrote there.
"""

from collections import defaultdict
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any

from elasticsearch import AsyncElasticsearch
from fastapi import Depends
from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from cipher.api.deps.elasticsearch import ElasticsearchClientDep
from cipher.api.settings import TextRanker, settings
from cipher.datastores import registry
from cipher.datastores.base.graph import GraphRepository
from cipher.datastores.base.retrieval import ChunkRetrievalRepository
from cipher.datastores.elasticsearch.projections import PROJECTIONS
from cipher.datastores.elasticsearch.write_through import project_changes, track_changes
from cipher.datastores.neo4j.config import neo4j_driver
from cipher.datastores.postgres.request_session import RequestSession
from cipher.datastores.postgres.scope import scoped
from cipher.datastores.postgres.tables.base import Base
from cipher.datastores.postgres.utils import wait_for_schema_setup
from cipher.datastores.registry import Backend
from cipher.schemas._base.exceptions import ConfigurationError

# The Postgres extension each keyword ranker needs; `core` needs none.
_RANKER_EXTENSION: dict[TextRanker, str] = {
    TextRanker.BIGM: "pg_bigm",
    TextRanker.PGROONGA: "pgroonga",
    TextRanker.PG_SEARCH: "pg_search",
}


@dataclass(frozen=True)
class Datastores:
    """The connections repositories need beyond a Postgres session; None where no repository uses that backend."""

    es_client: AsyncElasticsearch | None = None
    neo4j_driver: Any = None  # neo4j.AsyncDriver; the driver lives in the optional `neo4j` extra


def backend_for(repository: str) -> Backend:
    """The backend configured for `repository`."""
    return settings.datastore.backend_for(repository)


def graph_repository(session: AsyncSession, *, stores: Datastores) -> GraphRepository:
    """The configured graph repository on this session (Neo4j traversal also reads node details from Postgres)."""
    backend = backend_for("graph")
    cls = registry.implementation("graph", backend)
    if backend == Backend.NEO4J:
        if settings.neo4j is None:
            raise ConfigurationError("DATASTORE__* uses neo4j: set NEO4J__PASSWORD (and NEO4J__URI if not the default)")
        return cls(session=session, driver=stores.neo4j_driver, database=settings.neo4j.database)
    if backend == Backend.ELASTICSEARCH:
        return cls(client=stores.es_client)
    return cls(session=session)


def chunk_retrieval_repository(session: AsyncSession, *, stores: Datastores) -> ChunkRetrievalRepository:
    """The configured chunk store: Postgres over `chunk`, or Elasticsearch over the `cipher-chunks` read model."""
    backend = backend_for("chunk_retrieval")
    cls = registry.implementation("chunk_retrieval", backend)
    cfg = settings.retrieval
    common = {
        "session": session,
        "graph_repo": graph_repository(session, stores=stores),
        "graph_expand_entity_cap": cfg.graph_expand_entity_cap,
    }
    if backend == Backend.ELASTICSEARCH:
        return cls(client=stores.es_client, **common)
    return cls(text_ranker=cfg.text_ranker.value, **common)


@lru_cache(maxsize=1)
def get_async_engine_from_settings() -> AsyncEngine:
    """Return a cached AsyncEngine; called once per process."""
    postgres = settings.postgres
    if postgres is None:
        raise ConfigurationError("The API needs Postgres: set POSTGRES__* (host, port, credentials, database)")
    database_url = (
        f"postgresql+asyncpg://{postgres.username}:{postgres.password}"
        f"@{postgres.host}:{postgres.port}/{postgres.database}"
    )
    return create_async_engine(
        database_url,
        pool_size=postgres.pool_size,
        max_overflow=postgres.max_overflow,
        pool_pre_ping=True,
        # Compiling a page's query costs more than it saves (20-25% of the slowest pages on Enron). And plan each query
        # for its values: after five runs on a connection Postgres may keep one plan for any values, which for lists
        # of names read whole tables (0.25 s became 2.6 s).
        connect_args={"server_settings": {"jit": "off", "plan_cache_mode": "force_custom_plan"}},
    )


async def init_db_from_settings() -> None:
    """Create all tables and the extensions the running configuration needs.

    The core extensions are required. The one extra extension for the configured
    keyword ranker (`RETRIEVAL__TEXT_RANKER`) is *attempted*: if its package
    isn't installed the retrieval layer downgrades one rung
    (`_effective_ranker`), so it's logged, not fatal. `core` needs nothing extra
    and is always silent. See docs/search.md.
    """
    ranker_ext = _RANKER_EXTENSION.get(settings.retrieval.text_ranker)
    async with get_async_engine_from_settings().begin() as conn:
        await wait_for_schema_setup(conn)
        for ext in ("vector", "pg_trgm", "postgis", "unaccent"):
            await conn.execute(text(f"CREATE EXTENSION IF NOT EXISTS {ext}"))
        if ranker_ext is not None:
            try:
                # SAVEPOINT: a missing extension aborts its statement, and in
                # Postgres that poisons the whole transaction ("current
                # transaction is aborted") -- isolate it so `create_all` still runs.
                async with conn.begin_nested():
                    await conn.execute(text(f"CREATE EXTENSION IF NOT EXISTS {ranker_ext}"))
            except Exception as exc:  # noqa: BLE001 -- package may not be installed; retrieval downgrades
                logger.warning(
                    f"Keyword ranker {settings.retrieval.text_ranker.value!r} needs Postgres extension "
                    f"{ranker_ext!r}, which is unavailable ({exc.__class__.__name__}); retrieval will "
                    f"downgrade one rung. See docs/search.md."
                )
        await conn.run_sync(Base.metadata.create_all)


async def postgres_engine() -> AsyncGenerator[AsyncEngine]:
    """Lifespan dependency: extensions and tables exist before the first request; the pool closes at shutdown."""
    engine = get_async_engine_from_settings()
    try:
        await init_db_from_settings()
        yield engine
    finally:
        await engine.dispose()


PostgresEngineDep = Annotated[AsyncEngine, Depends(postgres_engine, scope="lifespan")]


def _projected() -> list:

    return [p for p in PROJECTIONS.values() if backend_for(p.repository) == Backend.ELASTICSEARCH]


class _ProjectingSession(AsyncSession):
    """A session whose commits also bring the Elasticsearch read model up to date with what they wrote."""

    def __init__(self, engine: AsyncEngine, *, es_client: AsyncElasticsearch) -> None:
        super().__init__(engine, expire_on_commit=False, sync_session_class=RequestSession)
        self.es_client = es_client

    async def commit(self) -> None:
        """Commit, then re-project the indices the written tables feed (`refresh=wait_for`)."""
        await super().commit()
        await project_changes(self, self.es_client, _projected())


def projected_session(engine: AsyncEngine, *, es_client: AsyncElasticsearch | None) -> AsyncSession:
    """A session: plain when every repository reads Postgres (or there is no client), else projecting.

    Either way its transactions are limited to the request's datasets (`postgres/scope.py`).
    """
    if es_client is None or not _projected():
        return scoped(AsyncSession(engine, expire_on_commit=False, sync_session_class=RequestSession))

    session = _ProjectingSession(engine, es_client=es_client)
    track_changes(session)
    return scoped(session)


@asynccontextmanager
async def get_session(stores: Datastores | None = None) -> AsyncGenerator[AsyncSession]:
    """A session outside request injection (startup, background tasks, scripts); the caller commits.

    expire_on_commit=False: rows read before a commit stay readable after it (a lazy load would fail outside an
    awaited context: MissingGreenlet). Without `stores` nothing is projected to Elasticsearch.
    """
    es_client = stores.es_client if stores else None
    async with projected_session(get_async_engine_from_settings(), es_client=es_client) as session:
        yield session


async def datastores(es_client: ElasticsearchClientDep, _postgres: PostgresEngineDep) -> AsyncGenerator[Datastores]:
    """Lifespan dependency: refuse to start on a backend with no implementation, open Neo4j if used, prepare the chunk store."""
    problems = registry.check(settings.datastore)
    if problems:
        raise ConfigurationError("DATASTORE__* selects backends with no implementation:\n  " + "\n  ".join(problems))
    by_backend: dict[Backend, list[str]] = defaultdict(list)
    for repository in registry.REPOSITORIES:
        by_backend[backend_for(repository)].append(repository)
    for backend, repositories in by_backend.items():
        logger.info(f"datastore {backend}: {', '.join(repositories)}")
    logger.info(f"chunk search text_ranker={settings.retrieval.text_ranker.value} (postgres only)")

    driver = None
    try:
        if Backend.NEO4J in by_backend:
            if settings.neo4j is None:
                raise ConfigurationError(
                    "DATASTORE__* uses neo4j: set NEO4J__PASSWORD (and NEO4J__URI if not the default)"
                )
            driver = neo4j_driver(settings.neo4j)
            await driver.verify_connectivity()
            logger.info(f"neo4j at {settings.neo4j.uri}")
        stores = Datastores(es_client=es_client, neo4j_driver=driver)
        async with get_session(stores) as session:
            await chunk_retrieval_repository(session, stores=stores).ensure_schema()
        yield stores
    finally:
        if driver is not None:
            await driver.close()


DatastoresDep = Annotated[Datastores, Depends(datastores, scope="lifespan")]


class RequestTransaction:
    """Everything one request writes to Postgres, saved together or not at all.

    Why: a route often writes through several repositories (deleting a dataset removes its enrichments, comments,
    chunks and then itself). If each saved its own part, an error halfway would leave a half-deleted dataset. So
    repositories never commit; this does, once, when the route returns.

    Most routes don't mention it. A route asks for `RequestTransactionDep` only to save early (`commit`) or to do
    something once the save has succeeded (`after_commit`).
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._after_commit: list[Callable[[], None]] = []

    def after_commit(self, action: Callable[[], None]) -> None:
        """Run `action` right after the next commit; never if the request fails and nothing is saved.

        Why: some things must not happen before the data is really saved. Clear a user's cached dataset access
        too early, and another request can re-read the old access and cache it again; clear it and then fail,
        and it was cleared for nothing.
        """
        self._after_commit.append(action)

    async def commit(self) -> None:
        """Save what was written so far now, instead of when the route returns; the next query starts a new transaction.

        Not needed for a normal write: that is saved when the route returns. Call it before something slow (an LLM
        call, copying files). An open transaction holds one of the few pooled database connections, and locks on
        the rows it wrote, so waiting inside one makes other requests queue behind this one.

        The cost: what was saved here stays saved even if the rest of the route fails.
        """
        if self.session.in_transaction():
            await self.session.commit()
        actions, self._after_commit = self._after_commit, []
        for action in actions:
            action()


async def request_transaction(stores: DatastoresDep) -> AsyncGenerator[RequestTransaction]:
    """Request dependency: commits when the route returns, or saves nothing if it raises.

    `scope="function"` below makes FastAPI commit before it sends the response. By default it would commit after,
    and a failed commit would already have been reported to the user as saved.
    """
    async with get_session(stores) as session:
        transaction = RequestTransaction(session)
        yield transaction
        await transaction.commit()


RequestTransactionDep = Annotated[RequestTransaction, Depends(request_transaction, scope="function")]


async def request_session(transaction: RequestTransactionDep) -> AsyncSession:
    """The session all of a request's repositories share.

    Why shared: a session is one connection and one transaction. With one per repository, a request could hold
    several connections while waiting for another, and enough of those at once left every request stuck.
    """
    return transaction.session


SessionDep = Annotated[AsyncSession, Depends(request_session)]
"""Runs one query at a time, so reads that run side by side need a `ParallelSessionDep` each."""


async def own_session(stores: DatastoresDep) -> AsyncGenerator[AsyncSession]:
    """Request dependency: a session apart from the request's own, for reads only (nothing commits it)."""
    async with get_session(stores) as session:
        yield session


ParallelSessionDep = Annotated[AsyncSession, Depends(own_session, use_cache=False, scope="function")]
"""A new session each time it is used. A session runs one query at a time, so searches side by side need one each."""

StreamSessionDep = Annotated[AsyncSession, Depends(own_session, scope="request")]
"""Open until a streamed answer ends. The request's own session closes before the first byte is sent, which is too soon
for chat: its tools query the database while the answer streams."""
