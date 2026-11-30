"""Which backends implement each repository, and the configuration that picks one.

Every repository the API reads from is listed here per backend as an implementation (a class path,
imported only when selected), `planned` or `unsupported`. Asking for a combination that does not
exist raises `BackendNotImplementedError`, never a silent fallback. Methods an implementation has not
built yet are declared with `@planned` / `@unsupported`, so the gap is visible in code and in
`cipher datastores`. See docs/elasticsearch-read-model.md.
"""

import inspect
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from functools import wraps
from importlib import import_module

from pydantic import BaseModel, Field, field_validator

from cipher.datastores.vector_search import VectorSearchConfig
from cipher.schemas._base.exceptions import BackendNotImplementedError


class Backend(StrEnum):
    POSTGRES = "postgres"
    ELASTICSEARCH = "elasticsearch"
    NEO4J = "neo4j"


class Support(StrEnum):
    IMPLEMENTED = "implemented"
    PLANNED = "planned"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class Unsupported:
    """A backend that will never implement a repository, and why."""

    reason: str


@dataclass(frozen=True)
class RepositorySpec:
    """One repository: its read interface (once extracted) and each backend's implementation."""

    interface: str | None
    backends: dict[Backend, str | Support | Unsupported] = field(default_factory=dict)


_PG = "cipher.datastores.postgres.repositories"
_ES = "cipher.datastores.elasticsearch.repositories"


def _spec(
    name: str,
    postgres_class: str,
    *,
    interface: str | None = None,
    elasticsearch: str | Support | Unsupported = Support.PLANNED,
    neo4j: str | Support | Unsupported = Support.UNSUPPORTED,
    module: str | None = None,
) -> RepositorySpec:
    return RepositorySpec(
        interface=interface,
        backends={
            Backend.POSTGRES: f"{_PG}.{module or name}:{postgres_class}",
            Backend.ELASTICSEARCH: elasticsearch,
            Backend.NEO4J: neo4j,
        },
    )


REPOSITORIES: dict[str, RepositorySpec] = {
    "chunk_retrieval": _spec(
        "chunk_retrieval",
        "PostgresChunkRetrievalRepository",
        interface="cipher.datastores.base.retrieval:ChunkRetrievalRepository",
        elasticsearch=f"{_ES}.chunk_retrieval:ElasticsearchChunkRetrievalRepository",
    ),
    "entity": _spec(
        "entity",
        "PostgresEntityRepository",
        interface="cipher.datastores.base.entity:EntityRepository",
        elasticsearch=f"{_ES}.entity:ElasticsearchEntityRepository",
    ),
    "mention": _spec(
        "mention",
        "PostgresMentionRepository",
        interface="cipher.datastores.base.mention:MentionRepository",
        elasticsearch=f"{_ES}.mention:ElasticsearchMentionRepository",
    ),
    "graph": _spec(
        "graph",
        "PostgresGraphRepository",
        interface="cipher.datastores.base.graph:GraphRepository",
        elasticsearch=f"{_ES}.graph:ElasticsearchGraphRepository",
        neo4j="cipher.datastores.neo4j.graph:Neo4jGraphRepository",
    ),
    "entity_match": _spec(
        "entity_match",
        "PostgresEntityMatchRepository",
        interface="cipher.datastores.base.entity_match:EntityMatchRepository",
        elasticsearch=f"{_ES}.entity_match:ElasticsearchEntityMatchRepository",
    ),
    "name_suggestion": _spec(
        "name_suggestion",
        "PostgresNameSuggestionRepository",
        interface="cipher.datastores.base.name_suggestion:NameSuggestionRepository",
        elasticsearch=f"{_ES}.name_suggestion:ElasticsearchNameSuggestionRepository",
    ),
    "relationship_candidate": _spec(
        "relationship_candidate",
        "PostgresRelationshipCandidateRepository",
        interface="cipher.datastores.base.relationship_candidate:RelationshipCandidateRepository",
        elasticsearch=f"{_ES}.relationship_candidate:ElasticsearchRelationshipCandidateRepository",
        module="entity_relationship_candidate",
    ),
    "mention_relationship": _spec(
        "mention_relationship",
        "PostgresMentionRelationshipRepository",
        interface="cipher.datastores.base.mention_relationship:MentionRelationshipRepository",
        elasticsearch=f"{_ES}.mention_relationship:ElasticsearchMentionRelationshipRepository",
    ),
    "file": _spec(
        "file",
        "PostgresFileRepository",
        interface="cipher.datastores.base.file:FileRepository",
        elasticsearch=f"{_ES}.file:ElasticsearchFileRepository",
    ),
    "extracted_text": _spec(
        "extracted_text",
        "PostgresExtractedTextRepository",
        interface="cipher.datastores.base.extracted_text:ExtractedTextRepository",
        elasticsearch=f"{_ES}.extracted_text:ElasticsearchExtractedTextRepository",
    ),
    "global_search": _spec(
        "global_search",
        "PostgresGlobalSearchRepository",
        interface="cipher.datastores.base.global_search:GlobalSearchRepository",
        elasticsearch=f"{_ES}.global_search:ElasticsearchGlobalSearchRepository",
    ),
    "image": _spec(
        "image",
        "PostgresImageRepository",
        interface="cipher.datastores.base.image:ImageRepository",
        elasticsearch=f"{_ES}.image:ElasticsearchImageRepository",
    ),
    "face": _spec(
        "face",
        "PostgresFaceRepository",
        interface="cipher.datastores.base.face:FaceRepository",
        elasticsearch=f"{_ES}.face:ElasticsearchFaceRepository",
    ),
    "face_match": _spec(
        "face_match",
        "PostgresFaceMatchRepository",
        interface="cipher.datastores.base.face_match:FaceMatchRepository",
        elasticsearch=f"{_ES}.face_match:ElasticsearchFaceMatchRepository",
    ),
    "person": _spec(
        "person",
        "PostgresPersonRepository",
        interface="cipher.datastores.base.person:PersonRepository",
        elasticsearch=f"{_ES}.person:ElasticsearchPersonRepository",
    ),
    "event": _spec(
        "event",
        "PostgresEventRepository",
        interface="cipher.datastores.base.event:EventRepository",
        elasticsearch=f"{_ES}.event:ElasticsearchEventRepository",
    ),
    "location": _spec(
        "location",
        "PostgresLocationRepository",
        interface="cipher.datastores.base.location:LocationRepository",
        elasticsearch=f"{_ES}.location:ElasticsearchLocationRepository",
    ),
    "table_mapping": _spec(
        "table_mapping",
        "PostgresTableMappingRepository",
        interface="cipher.datastores.base.table_mapping:TableMappingRepository",
        elasticsearch=f"{_ES}.table_mapping:ElasticsearchTableMappingRepository",
    ),
    "tag": _spec(
        "tag",
        "PostgresTagRepository",
        interface="cipher.datastores.base.tag:TagRepository",
        elasticsearch=f"{_ES}.tag:ElasticsearchTagRepository",
    ),
    "user": _spec(
        "user",
        "PostgresUserRepository",
        interface="cipher.datastores.base.user:UserRepository",
        elasticsearch=f"{_ES}.user:ElasticsearchUserRepository",
    ),
    "dataset": _spec(
        "dataset",
        "PostgresDatasetRepository",
        interface="cipher.datastores.base.dataset:DatasetRepository",
        elasticsearch=f"{_ES}.dataset:ElasticsearchDatasetRepository",
    ),
    "dataset_profile": _spec(
        "dataset_profile",
        "PostgresDatasetProfileRepository",
        interface="cipher.datastores.base.dataset_profile:DatasetProfileRepository",
        elasticsearch=f"{_ES}.dataset_profile:ElasticsearchDatasetProfileRepository",
    ),
    "search_record": _spec(
        "search_record",
        "PostgresSearchRecordRepository",
        interface="cipher.datastores.base.search_record:SearchRecordRepository",
        elasticsearch=f"{_ES}.search_record:ElasticsearchSearchRecordRepository",
    ),
    "comment": _spec(
        "comment",
        "PostgresCommentRepository",
        interface="cipher.datastores.base.comment:CommentRepository",
        elasticsearch=f"{_ES}.comment:ElasticsearchCommentRepository",
    ),
}

_EXTRA = {Backend.POSTGRES: "postgres", Backend.ELASTICSEARCH: "elasticsearch", Backend.NEO4J: "neo4j"}


class DatastoreConfig(BaseModel):
    """Which backend serves each repository's reads. A `datastore` field on a settings class, so `DATASTORE__*`."""

    backend: Backend = Field(default=Backend.POSTGRES, description="Backend for every repository not overridden")
    overrides: dict[str, Backend] = Field(
        default_factory=dict, description='Per-repository backend, e.g. {"graph": "neo4j", "tag": "postgres"}'
    )
    vectors: VectorSearchConfig = Field(
        default_factory=VectorSearchConfig, description="Nearest-neighbour recall vs speed (`DATASTORE__VECTORS__*`)"
    )

    @field_validator("overrides")
    @classmethod
    def _known_repositories(cls, overrides: dict[str, Backend]) -> dict[str, Backend]:
        unknown = sorted(set(overrides) - set(REPOSITORIES))
        if unknown:
            raise ValueError(f"unknown repositories {unknown}; known: {sorted(REPOSITORIES)}")
        return overrides

    def backend_for(self, repository: str) -> Backend:
        """The backend configured for `repository`."""
        return self.overrides.get(repository, self.backend)


def support(repository: str, backend: Backend) -> Support:
    """Whether `backend` implements `repository`."""
    entry = REPOSITORIES[repository].backends.get(backend, Support.UNSUPPORTED)
    if isinstance(entry, str) and ":" in entry:
        return Support.IMPLEMENTED
    return Support.UNSUPPORTED if isinstance(entry, Unsupported) else Support(entry)


def implementation(repository: str, backend: Backend) -> type:
    """Import and return `backend`'s class for `repository`.

    Raises:
        BackendNotImplementedError: `backend` has no implementation (planned or unsupported).
        ImportError: the backend's client library is not installed; names the extra to install.
    """
    entry = REPOSITORIES[repository].backends.get(backend, Support.UNSUPPORTED)
    found = support(repository, backend)
    if found != Support.IMPLEMENTED:
        reason = entry.reason if isinstance(entry, Unsupported) else None
        raise BackendNotImplementedError(repository=repository, backend=backend, support=found, reason=reason)
    module_path, class_name = str(entry).split(":")
    try:
        return getattr(import_module(module_path), class_name)
    except ModuleNotFoundError as exc:
        raise ImportError(
            f"{repository} on {backend} needs `cipher-datastores[{_EXTRA[backend]}]` ({exc.name} is not installed)"
        ) from exc


def check(config: DatastoreConfig) -> list[str]:
    """Every repository whose configured backend has no implementation, as readable lines."""
    problems = []
    for repository in REPOSITORIES:
        backend = config.backend_for(repository)
        found = support(repository, backend)
        if found != Support.IMPLEMENTED:
            problems.append(f"{repository}: {backend} is {found}, not implemented")
    return problems


def _repository_and_backend(cls: type) -> tuple[str, str]:
    """`ElasticsearchEntityMatchRepository` -> ("entity_match", "elasticsearch")."""
    for backend in Backend:
        prefix = backend.value.capitalize()
        if cls.__name__.startswith(prefix):
            stem = cls.__name__.removeprefix(prefix).removesuffix("Repository")
            return re.sub(r"(?<!^)(?=[A-Z])", "_", stem).lower(), backend.value
    return cls.__name__, "unknown"


def _not_built(support_level: Support, reason: str | None) -> Callable:
    def decorate(method: Callable) -> Callable:
        @wraps(method)
        async def raise_not_built(self, *args, **kwargs):
            repository, backend = _repository_and_backend(type(self))
            raise BackendNotImplementedError(
                repository=repository, backend=backend, method=method.__name__, support=support_level, reason=reason
            )

        raise_not_built.__support__ = support_level
        raise_not_built.__support_reason__ = reason
        return raise_not_built

    return decorate


planned: Callable[[Callable], Callable] = _not_built(Support.PLANNED, None)
"""Mark a method this backend will implement but has not yet; calling it raises `BackendNotImplementedError`."""


def unsupported(*, reason: str) -> Callable[[Callable], Callable]:
    """Mark a method this backend will never implement, and why; calling it raises `BackendNotImplementedError`."""
    return _not_built(Support.UNSUPPORTED, reason)


@dataclass(frozen=True)
class MethodSupport:
    """One interface method on one backend."""

    method: str
    support: Support
    reason: str | None = None


def method_support(repository: str, backend: Backend) -> list[MethodSupport]:
    """Each interface method of `repository` and whether `backend`'s class implements it (empty without an interface)."""
    spec = REPOSITORIES[repository]
    if spec.interface is None or support(repository, backend) != Support.IMPLEMENTED:
        return []
    module_path, class_name = spec.interface.split(":")
    interface = getattr(import_module(module_path), class_name)
    cls = implementation(repository, backend)
    rows = []
    for name in sorted(interface.__abstractmethods__):
        method = inspect.getattr_static(cls, name)
        level = getattr(method, "__support__", Support.IMPLEMENTED)
        rows.append(MethodSupport(method=name, support=level, reason=getattr(method, "__support_reason__", None)))
    return rows
