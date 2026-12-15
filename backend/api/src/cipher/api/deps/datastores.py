"""Repositories the API reads through, each on the backend `DATASTORE__*` picks (docs/datastores.md).

`*RepositoryDep` types are the read interfaces (`cipher.datastores.base`), resolved through the
registry; write routes keep the Postgres classes (`*DatastoreDep` in `deps/postgres.py`).
"""

from collections import defaultdict
from collections.abc import AsyncGenerator, Callable
from typing import Annotated

from elasticsearch import AsyncElasticsearch
from fastapi import Depends
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from cipher.api.deps.elasticsearch import ElasticsearchClientDep
from cipher.api.deps.postgres import PostgresReadyDep, get_session
from cipher.api.settings import Settings
from cipher.datastores import registry
from cipher.datastores.base.comment import CommentRepository
from cipher.datastores.base.dataset import DatasetRepository
from cipher.datastores.base.dataset_profile import DatasetProfileRepository
from cipher.datastores.base.entity import EntityRepository
from cipher.datastores.base.entity_match import EntityMatchRepository
from cipher.datastores.base.event import EventRepository
from cipher.datastores.base.extracted_text import ExtractedTextRepository
from cipher.datastores.base.face import FaceRepository
from cipher.datastores.base.face_match import FaceMatchRepository
from cipher.datastores.base.file import FileRepository
from cipher.datastores.base.global_search import GlobalSearchRepository
from cipher.datastores.base.graph import GraphRepository
from cipher.datastores.base.image import ImageRepository
from cipher.datastores.base.location import LocationRepository
from cipher.datastores.base.mention import MentionRepository
from cipher.datastores.base.mention_relationship import MentionRelationshipRepository
from cipher.datastores.base.name_suggestion import NameSuggestionRepository
from cipher.datastores.base.person import PersonRepository
from cipher.datastores.base.relationship_candidate import RelationshipCandidateRepository
from cipher.datastores.base.retrieval import ChunkRetrievalRepository
from cipher.datastores.base.search_record import SearchRecordRepository
from cipher.datastores.base.table_mapping import TableMappingRepository
from cipher.datastores.base.tag import TagRepository
from cipher.datastores.base.user import UserRepository
from cipher.datastores.postgres.scope import scoped
from cipher.datastores.registry import Backend
from cipher.schemas._base.exceptions import BackendNotImplementedError, ConfigurationError

settings = Settings()
# Set by the `datastores` lifespan dependency for the code that builds sessions and graph repositories
# outside request injection (the write-through commit, `graph_repository`).
_neo4j_driver = None
_es_client = None


def backend_for(repository: str) -> Backend:
    """The backend configured for `repository`."""
    return settings.datastore.backend_for(repository)


async def datastores(es_client: ElasticsearchClientDep, _postgres: PostgresReadyDep) -> AsyncGenerator[None]:
    """Lifespan dependency: refuse to start on a backend with no implementation, open Neo4j if used, prepare the chunk store."""
    global _neo4j_driver, _es_client
    _es_client = es_client
    problems = registry.check(settings.datastore)
    if problems:
        raise ConfigurationError("DATASTORE__* selects backends with no implementation:\n  " + "\n  ".join(problems))
    by_backend: dict[Backend, list[str]] = defaultdict(list)
    for repository in registry.REPOSITORIES:
        by_backend[backend_for(repository)].append(repository)
    for backend, repositories in by_backend.items():
        logger.info(f"datastore {backend}: {', '.join(repositories)}")
    logger.info(f"chunk search text_ranker={settings.retrieval.text_ranker.value} (postgres only)")

    if Backend.NEO4J in by_backend:
        from cipher.datastores.neo4j.config import neo4j_driver

        if settings.neo4j is None:
            raise ConfigurationError("DATASTORE__* uses neo4j: set NEO4J__PASSWORD (and NEO4J__URI if not the default)")
        _neo4j_driver = neo4j_driver(settings.neo4j)
        await _neo4j_driver.verify_connectivity()
        logger.info(f"neo4j at {settings.neo4j.uri}")
    try:
        async with get_session() as session:
            await chunk_retrieval_repository(session, es_client=es_client).ensure_schema()
        yield
    finally:
        if _neo4j_driver is not None:
            await _neo4j_driver.close()
            _neo4j_driver = None
        _es_client = None


DatastoresReadyDep = Annotated[None, Depends(datastores, scope="lifespan")]


def _projected() -> list:
    from cipher.datastores.elasticsearch.projections import PROJECTIONS

    return [p for p in PROJECTIONS.values() if backend_for(p.repository) == Backend.ELASTICSEARCH]


class _ProjectingSession(AsyncSession):
    """A session whose commits also bring the Elasticsearch read model up to date with what they wrote."""

    async def commit(self) -> None:
        """Commit, then re-project the indices the written tables feed (`refresh=wait_for`)."""
        from cipher.datastores.elasticsearch.write_through import project_changes

        await super().commit()
        if _es_client is not None:
            await project_changes(self, _es_client, _projected())


def projected_session(engine: AsyncEngine) -> AsyncSession:
    """A request session: plain when every repository reads Postgres, projecting when some read Elasticsearch.

    Either way its transactions are limited to the request's datasets (`postgres/scope.py`).
    """
    if not _projected():
        return scoped(AsyncSession(engine, expire_on_commit=False))
    from cipher.datastores.elasticsearch.write_through import track_changes

    session = _ProjectingSession(engine, expire_on_commit=False)
    track_changes(session)
    return scoped(session)


def graph_repository(session: AsyncSession) -> GraphRepository:
    """The configured graph repository on this session (Neo4j traversal also reads node details from Postgres)."""
    backend = backend_for("graph")
    cls = registry.implementation("graph", backend)
    if backend == Backend.NEO4J:
        return cls(session=session, driver=_neo4j_driver, database=settings.neo4j.database)
    if backend == Backend.ELASTICSEARCH:
        return cls(client=_es_client)
    return cls(session=session)


def chunk_retrieval_repository(
    session: AsyncSession, *, es_client: AsyncElasticsearch | None
) -> ChunkRetrievalRepository:
    """The configured chunk store: Postgres over `chunk`, or Elasticsearch over the `cipher-chunks` read model."""
    backend = backend_for("chunk_retrieval")
    cls = registry.implementation("chunk_retrieval", backend)
    cfg = settings.retrieval
    common = {
        "session": session,
        "graph_repo": graph_repository(session),
        "graph_expand_entity_cap": cfg.graph_expand_entity_cap,
    }
    if backend == Backend.ELASTICSEARCH:
        return cls(
            client=es_client,
            graph_repo=common["graph_repo"],
            graph_expand_entity_cap=common["graph_expand_entity_cap"],
        )
    return cls(text_ranker=cfg.text_ranker.value, **common)


async def get_graph_repository() -> AsyncGenerator[GraphRepository, None]:
    """The configured graph repository."""
    async with get_session() as session:
        yield graph_repository(session)


async def get_chunk_retrieval_repository(
    es_client: ElasticsearchClientDep,
) -> AsyncGenerator[ChunkRetrievalRepository, None]:
    """The configured chunk store."""
    async with get_session() as session:
        yield chunk_retrieval_repository(session, es_client=es_client)


def repository_dependency(repository: str) -> Callable[..., AsyncGenerator]:
    """A dependency yielding `repository` on its configured backend: Postgres classes take a session, Elasticsearch a client."""

    async def dependency(es_client: ElasticsearchClientDep) -> AsyncGenerator:
        backend = backend_for(repository)
        cls = registry.implementation(repository, backend)
        if backend == Backend.POSTGRES:
            async with get_session() as session:
                yield cls(session=session)
        elif backend == Backend.ELASTICSEARCH:
            yield cls(client=es_client)
        else:
            raise BackendNotImplementedError(
                repository=repository,
                backend=backend,
                support="unsupported",
                reason="no generic wiring for this backend",
            )

    return dependency


ChunkRetrievalRepositoryDep = Annotated[ChunkRetrievalRepository, Depends(get_chunk_retrieval_repository)]
GraphRepositoryDep = Annotated[GraphRepository, Depends(get_graph_repository)]
EntityRepositoryDep = Annotated[EntityRepository, Depends(repository_dependency("entity"))]
EntityMatchRepositoryDep = Annotated[EntityMatchRepository, Depends(repository_dependency("entity_match"))]
MentionRepositoryDep = Annotated[MentionRepository, Depends(repository_dependency("mention"))]
FileRepositoryDep = Annotated[FileRepository, Depends(repository_dependency("file"))]
ExtractedTextRepositoryDep = Annotated[ExtractedTextRepository, Depends(repository_dependency("extracted_text"))]
ImageRepositoryDep = Annotated[ImageRepository, Depends(repository_dependency("image"))]
FaceRepositoryDep = Annotated[FaceRepository, Depends(repository_dependency("face"))]
FaceMatchRepositoryDep = Annotated[FaceMatchRepository, Depends(repository_dependency("face_match"))]
PersonRepositoryDep = Annotated[PersonRepository, Depends(repository_dependency("person"))]
EventRepositoryDep = Annotated[EventRepository, Depends(repository_dependency("event"))]
LocationRepositoryDep = Annotated[LocationRepository, Depends(repository_dependency("location"))]
TableMappingRepositoryDep = Annotated[TableMappingRepository, Depends(repository_dependency("table_mapping"))]
TagRepositoryDep = Annotated[TagRepository, Depends(repository_dependency("tag"))]
CommentRepositoryDep = Annotated[CommentRepository, Depends(repository_dependency("comment"))]
SearchRecordRepositoryDep = Annotated[SearchRecordRepository, Depends(repository_dependency("search_record"))]
GlobalSearchRepositoryDep = Annotated[GlobalSearchRepository, Depends(repository_dependency("global_search"))]
UserRepositoryDep = Annotated[UserRepository, Depends(repository_dependency("user"))]
DatasetRepositoryDep = Annotated[DatasetRepository, Depends(repository_dependency("dataset"))]
DatasetProfileRepositoryDep = Annotated[DatasetProfileRepository, Depends(repository_dependency("dataset_profile"))]
NameSuggestionRepositoryDep = Annotated[NameSuggestionRepository, Depends(repository_dependency("name_suggestion"))]
RelationshipCandidateRepositoryDep = Annotated[
    RelationshipCandidateRepository, Depends(repository_dependency("relationship_candidate"))
]
MentionRelationshipRepositoryDep = Annotated[
    MentionRelationshipRepository, Depends(repository_dependency("mention_relationship"))
]
