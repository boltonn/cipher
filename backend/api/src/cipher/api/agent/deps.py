"""Dependencies injected into every agent tool call."""

import asyncio
from dataclasses import dataclass, field
from typing import Annotated, Any

from clir.api.deps import AsyncTextEmbeddingModel
from face.api.deps import AsyncInsightFaceModel
from fastapi import Depends
from setfitcv.api.deps import AsyncImageEmbeddingModel
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.api.deps.access import DatasetAccess
from cipher.api.deps.connections import (
    Datastores,
    DatastoresDep,
    StreamSessionDep,
    chunk_retrieval_repository,
    graph_repository,
)
from cipher.api.deps.datastores import build_repository
from cipher.api.deps.postgres import end_transactions
from cipher.datastores.base.dataset import DatasetRepository
from cipher.datastores.base.dataset_profile import DatasetProfileRepository
from cipher.datastores.base.entity import EntityRepository
from cipher.datastores.base.entity_match import EntityMatchRepository
from cipher.datastores.base.event import EventRepository
from cipher.datastores.base.extracted_text import ExtractedTextRepository
from cipher.datastores.base.face import FaceRepository
from cipher.datastores.base.file import FileRepository
from cipher.datastores.base.graph import GraphRepository
from cipher.datastores.base.image import ImageRepository
from cipher.datastores.base.mention import MentionRepository
from cipher.datastores.base.retrieval import ChunkRetrievalRepository
from cipher.schemas.graph.event import EventSearchParameters
from cipher.schemas.ingestion.file import FiletypeCoverage
from cipher.schemas.interaction.chat import ChatAutonomy, RelevanceJudgments


@dataclass(frozen=True)
class Attachment:
    """A file the analyst attached to a chat message, numbered from 1 in the conversation."""

    number: int
    name: str
    media_type: str
    data: bytes
    filetype: str = "unknown"
    filetype_group: str = "unknown"

    @property
    def is_image(self) -> bool:
        """Whether it's a picture (photo, scan), rather than a document or an email."""
        return self.filetype_group == "image"


@dataclass
class ChatRepositories:
    """What the agent's tools read, on a session that lives as long as the answer streams."""

    chunks: ChunkRetrievalRepository
    datasets: DatasetRepository
    dataset_profiles: DatasetProfileRepository
    files: FileRepository
    images: ImageRepository
    events: EventRepository
    entities: EntityRepository
    entity_matches: EntityMatchRepository
    mentions: MentionRepository
    graph: GraphRepository
    extracted_text: ExtractedTextRepository
    faces: FaceRepository


def chat_repositories(session: AsyncSession, *, stores: Datastores) -> ChatRepositories:
    """Every repository a chat reads, each on its configured backend."""

    def on(repository: str) -> Any:
        return build_repository(repository, session=session, stores=stores)

    return ChatRepositories(
        chunks=chunk_retrieval_repository(session, stores=stores),
        datasets=on("dataset"),
        dataset_profiles=on("dataset_profile"),
        files=on("file"),
        images=on("image"),
        events=on("event"),
        entities=on("entity"),
        entity_matches=on("entity_match"),
        mentions=on("mention"),
        graph=graph_repository(session, stores=stores),
        extracted_text=on("extracted_text"),
        faces=on("face"),
    )


async def get_chat_repositories(session: StreamSessionDep, stores: DatastoresDep) -> ChatRepositories:
    """The request's own session closes before the first byte is sent, so a chat reads through its own."""
    return chat_repositories(session, stores=stores)


ChatRepositoriesDep = Annotated[ChatRepositories, Depends(get_chat_repositories)]


@dataclass
class ChatDeps:
    """Everything the agent's tools need to answer a turn.

    `access` is the chat's dataset scope, fixed server-side for the whole request: the
    user's access narrowed to the datasets picked in the chat UI (all of theirs when none
    are). Every tool that returns dataset content -- passages, file text, mentions, email
    counts -- reads only those datasets; the tools never take a dataset from the model.
    The entity graph is shared and stays open.
    """

    access: DatasetAccess
    chunks: ChunkRetrievalRepository
    embedding_model: AsyncTextEmbeddingModel
    image_model: AsyncImageEmbeddingModel
    datasets: DatasetRepository
    dataset_profiles: DatasetProfileRepository
    files: FileRepository
    images: ImageRepository
    events: EventRepository
    entities: EntityRepository
    entity_matches: EntityMatchRepository
    mentions: MentionRepository
    graph: GraphRepository
    extracted_text: ExtractedTextRepository
    autonomy: ChatAutonomy = ChatAutonomy.GUIDED
    relevance: RelevanceJudgments | None = None
    faces: FaceRepository | None = None
    face_model: AsyncInsightFaceModel | None = None
    # Images the model can see at once (the local server takes one per request); None is no limit.
    max_images: int | None = None
    attachments: list[Attachment] = field(default_factory=list)
    _contents: tuple[list[FiletypeCoverage], int] | None = field(default=None, init=False, repr=False)
    _root: str | None = field(default=None, init=False, repr=False)
    _contents_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False, repr=False)

    @property
    def dataset_id(self) -> str | None:
        """The one dataset the chat is scoped to, if exactly one -- used to focus graph lookups."""
        ids = self.access.dataset_ids
        return next(iter(ids)) if ids is not None and len(ids) == 1 else None

    @property
    def dataset_ids(self) -> list[str] | None:
        """The chat's datasets as a filter (None = every dataset, admin)."""
        return sorted(self.access.dataset_ids) if self.access.dataset_ids is not None else None

    async def contents(self) -> tuple[list[FiletypeCoverage], int]:
        """What the chat's datasets hold: files per filetype group (and how many are searchable), and events.

        Looked up once per turn; tools that couldn't return anything for this data are hidden by it.
        """
        async with self._contents_lock:
            if self._contents is None:
                coverage = await self.files.searchable_coverage(dataset_ids=self.dataset_ids)
                events = await self.events.list_events(EventSearchParameters(dataset_ids=self.dataset_ids, limit=1))
                self._contents = (coverage, events.total)
                await self.release()
            return self._contents

    async def root(self) -> str:
        """The folder the collection was loaded from (ends in "/"); paths are shown to the model below it."""
        async with self._contents_lock:
            if self._root is None:
                self._root = await self.files.common_folder(dataset_ids=self.dataset_ids)
                await self.release()
            return self._root

    async def release(self) -> None:
        """End every repository's transaction, so none is held while the model thinks."""
        await end_transactions(
            self.chunks,
            self.datasets,
            self.dataset_profiles,
            self.files,
            self.images,
            self.events,
            self.entities,
            self.entity_matches,
            self.mentions,
            self.graph,
            self.extracted_text,
            *([self.faces] if self.faces is not None else []),
        )

    async def relative(self, path: str) -> str:
        """`path` as seen from the collection's top folder ("/Pictures/x.jpg")."""
        root = await self.root()
        return "/" + path[len(root) :] if path.startswith(root) else path

    async def absolute(self, path: str) -> str:
        """A path the model gave (relative to the collection's top folder) as stored."""
        root = await self.root()
        return path if path.startswith(root) else root + path.lstrip("/")

    async def file_count(self, filetype_group: str) -> int:
        """How many files of one filetype group the chat's datasets hold."""
        coverage, _ = await self.contents()
        return next((group.file_count for group in coverage if group.filetype_group == filetype_group), 0)
