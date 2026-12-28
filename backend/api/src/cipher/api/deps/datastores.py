"""The repositories routes use, each on the backend `DATASTORE__*` picks (docs/datastores.md).

A `*RepositoryDep` is one concept (images, people), read and written through its interface
(`cipher.datastores.base`), so a route is the same on every backend. Repositories only Postgres has are in
`deps/postgres.py`. A request's Postgres repositories share its one session and transaction (`RequestTransactionDep`).
"""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.api.deps.connections import (
    Datastores,
    DatastoresDep,
    ParallelSessionDep,
    SessionDep,
    backend_for,
    chunk_retrieval_repository,
    graph_repository,
)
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
from cipher.schemas._base.exceptions import BackendNotImplementedError


async def get_graph_repository(session: SessionDep, stores: DatastoresDep) -> GraphRepository:
    """The configured graph repository."""
    return graph_repository(session, stores=stores)


async def get_chunk_retrieval_repository(session: SessionDep, stores: DatastoresDep) -> ChunkRetrievalRepository:
    """The configured chunk store."""
    return chunk_retrieval_repository(session, stores=stores)


def repository_dependency(repository: str) -> Callable[..., object]:
    """A dependency yielding `repository` on its configured backend: Postgres classes take a session, Elasticsearch a client."""

    async def dependency(session: SessionDep, stores: DatastoresDep) -> object:
        return build_repository(repository, session=session, stores=stores)

    return dependency


def build_repository(repository: str, *, session: AsyncSession, stores: Datastores) -> Any:
    """`repository` on its configured backend, reading through `session` or the Elasticsearch client."""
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


async def get_parallel_chunk_retrieval_repository(
    session: ParallelSessionDep, stores: DatastoresDep
) -> ChunkRetrievalRepository:
    """The chunk store on a session of its own."""
    return chunk_retrieval_repository(session, stores=stores)


async def get_parallel_image_repository(session: ParallelSessionDep, stores: DatastoresDep) -> ImageRepository:
    """The image repository on a session of its own."""
    return build_repository("image", session=session, stores=stores)


ParallelChunkRetrievalRepositoryDep = Annotated[
    ChunkRetrievalRepository, Depends(get_parallel_chunk_retrieval_repository)
]
ParallelImageRepositoryDep = Annotated[ImageRepository, Depends(get_parallel_image_repository)]
"""For a route that searches text and images while it runs other reads."""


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
