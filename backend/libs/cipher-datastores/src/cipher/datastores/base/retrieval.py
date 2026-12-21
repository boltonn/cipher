"""Chunk retrieval reads (keyword + semantic + entity + graph), independent of the backend.

`PostgresChunkRetrievalRepository` implements this over the `chunk` table joined to `mention`;
`ElasticsearchChunkRetrievalRepository` over the `cipher-chunks` read model, projected from that table.
Chunks are written only to Postgres (the Postgres class's `upsert_chunks` and friends, called by
`embed-text`). `DATASTORE__*` selects the backend. See docs/search.md.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from cipher.schemas._base.common import PaginatedResponse
from cipher.schemas.content.results import PaginatedFileSearchResponse
from cipher.schemas.content.search import (
    ChunkHybridSearchRequest,
    ChunkSemanticSearchRequest,
    ChunkTextSearchRequest,
    RetrievalMode,
    RetrievalQuery,
    SourceValueCount,
    TextChunk,
)


@dataclass(frozen=True)
class ChunkSpan:
    """One chunk's identity + character span, for the mention -> chunk bisect."""

    chunk_id: str
    start_offset: int
    end_offset: int


class ChunkRetrievalRepository(ABC):
    """Ranked chunk search, a file's chunk spans and summaries."""

    @abstractmethod
    async def search(self, query: RetrievalQuery) -> PaginatedFileSearchResponse:
        """Rank chunks by `query.mode`, apply every filter, group by text (one result per text).

        Returns a `PaginatedFileSearchResponse` whose `data` is a list of `FileSearchResult`, each shown through the
        earliest copy the reader can see that passes the copy-level filters (`file_id`); its chunks carry
        `copy_count` / `dataset_count` over what the reader can see. `total` counts texts.
        """

    # ---- request-model shims (the /search routes call these) ----

    async def search_text(self, request: ChunkTextSearchRequest) -> PaginatedResponse:
        """`ChunkTextSearchRequest` -> `search(mode=keyword)`."""
        return await self.search(
            RetrievalQuery(
                mode=RetrievalMode.KEYWORD,
                text=request.query,
                exact_match=request.exact_match,
                filters=request.filters,
                graph_expand=request.graph_expand,
                page=request.page,
                limit=request.limit,
                sort_order=request.sort_order,
            )
        )

    async def search_semantic(self, request: ChunkSemanticSearchRequest) -> PaginatedResponse:
        """`ChunkSemanticSearchRequest` -> `search(mode=semantic)`."""
        return await self.search(
            RetrievalQuery(
                mode=RetrievalMode.SEMANTIC,
                embedding=list(request.embedding),
                filters=request.filters,
                graph_expand=request.graph_expand,
                min_similarity=request.min_similarity,
                page=request.page,
                limit=request.limit,
                sort_order=request.sort_order,
            )
        )

    async def search_hybrid(self, request: ChunkHybridSearchRequest) -> PaginatedResponse:
        """`ChunkHybridSearchRequest` -> `search(mode=hybrid)`."""
        return await self.search(
            RetrievalQuery(
                mode=RetrievalMode.HYBRID,
                text=request.query,
                embedding=list(request.embedding),
                filters=request.filters,
                graph_expand=request.graph_expand,
                min_similarity=request.min_similarity,
                page=request.page,
                limit=request.limit,
                sort_order=request.sort_order,
            )
        )

    @abstractmethod
    async def spans_for_file(self, file_id: str) -> list[ChunkSpan]:
        """Every chunk's id + span of the file's text, ordered by `start_offset` (shared by every copy)."""

    @abstractmethod
    async def summary_for(self, *, content_key: str) -> TextChunk | None:
        """The summary chunk of a text, or of the bytes of a file without text, if one was written (shared by every copy)."""

    @abstractmethod
    async def language_facets(self, *, dataset_ids: list[str] | None) -> list[SourceValueCount]:
        """Each detected passage language (ISO 639-1) with the number of texts in it, most first."""

    @abstractmethod
    async def delete_by_dataset_id(self, dataset_id: str) -> int:
        """Delete the text chunks of the texts only this dataset holds (summaries survive); how many.

        A text another dataset also holds keeps its chunks (and is not embedded again).
        """

    @abstractmethod
    async def delete_text_chunks(self) -> int:
        """Delete every text chunk in every dataset (summaries survive), e.g. for a new embedding model; how many."""

    @abstractmethod
    async def detach_dataset(self, dataset_id: str) -> int:
        """Take a dataset off every chunk (summaries included), deleting the ones no other dataset holds; how many went."""

    @abstractmethod
    async def ensure_schema(self) -> None:
        """Create the backend's index/mapping if absent (idempotent, startup-safe).

        For Postgres this is the ranker-specific keyword index on `chunk.text`
        (`RETRIEVAL__TEXT_RANKER`); the table and portable indexes come from
        migrations.
        """
