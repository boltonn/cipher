"""Repositories the API reads through, each on the backend `DATASTORE__*` picks (docs/datastores.md).

`*RepositoryDep` types are the read interfaces (`cipher.datastores.base`), resolved through the
registry; write routes keep the Postgres classes (`*DatastoreDep` in `deps/postgres.py`).
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.api.deps.connections import Datastores, DatastoresDep, SessionDep, backend_for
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
from cipher.datastores.registry import Backend
from cipher.schemas._base.exceptions import BackendNotImplementedError, ConfigurationError

settings = Settings()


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
        return cls(
            client=stores.es_client,
            graph_repo=common["graph_repo"],
            graph_expand_entity_cap=common["graph_expand_entity_cap"],
        )
    return cls(text_ranker=cfg.text_ranker.value, **common)


async def get_graph_repository(session: SessionDep, stores: DatastoresDep) -> GraphRepository:
    """The configured graph repository."""
    return graph_repository(session, stores=stores)


async def get_chunk_retrieval_repository(session: SessionDep, stores: DatastoresDep) -> ChunkRetrievalRepository:
    """The configured chunk store."""
    return chunk_retrieval_repository(session, stores=stores)


def repository_dependency(repository: str) -> Callable[..., object]:
    """A dependency yielding `repository` on its configured backend: Postgres classes take a session, Elasticsearch a client."""

    async def dependency(session: SessionDep, stores: DatastoresDep) -> object:
        backend = backend_for(repository)
        cls = registry.implementation(repository, backend)
        if backend == Backend.POSTGRES:
            return cls(session=session)
        if backend == Backend.ELASTICSEARCH:
            return cls(client=stores.es_client)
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
