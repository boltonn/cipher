"""Chunk retrieval reads (keyword + semantic + entity + graph), independent of the backend.

`PostgresChunkRetrievalRepository` implements this over the `chunk` table joined to `mention`;
`ElasticsearchChunkRetrievalRepository` over the `cipher-chunks` read model, projected from that table.
Chunks are written only to Postgres (the Postgres class's `upsert_chunks` and friends, called by
`embed-text`). `DATASTORE__*` selects the backend. See docs/search.md.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from cipher.schemas._base.common import PaginatedResponse
from cipher.schemas.content.results import FileSearchResult  # noqa: F401  (documents `search()` payload)
from cipher.schemas.content.search import RetrievalQuery, SourceValueCount, TextChunk


@dataclass(frozen=True)
class ChunkSpan:
    """One chunk's identity + character span, for the mention -> chunk bisect."""

    chunk_id: str
    start_offset: int
    end_offset: int


class ChunkRetrievalRepository(ABC):
    """Ranked chunk search, a file's chunk spans and summaries."""

    @abstractmethod
    async def search(self, query: RetrievalQuery) -> PaginatedResponse:
        """Rank chunks by `query.mode`, apply every filter, group by file.

        Returns a `PaginatedResponse` whose `data` is a list of `FileSearchResult`.
        `total` is a true distinct-file count and a page is exactly `limit` files,
        matching the current `/search` contract.
        """

    @abstractmethod
    async def spans_for_file(self, file_id: str) -> list[ChunkSpan]:
        """Every chunk's id + span for a file, ordered by `start_offset`.

        The input to the mention -> chunk assignment at extraction time. Resolves
        through `duplicate_file_ids`, so a content-duplicate file returns the
        shared rows.
        """

    @abstractmethod
    async def summary_for(self, *, dataset_id: str, sha256: str) -> TextChunk | None:
        """The dataset's summary chunk for this content, if one was written."""

    @abstractmethod
    async def language_facets(self, *, dataset_ids: list[str] | None) -> list[SourceValueCount]:
        """Each detected passage language (ISO 639-1) with the number of files that have text in it, most first."""

    @abstractmethod
    async def delete_by_dataset_id(self, dataset_id: str) -> int:
        """Delete every text chunk in a dataset (summaries, an LLM call each, survive); the number deleted."""

    @abstractmethod
    async def ensure_schema(self) -> None:
        """Create the backend's index/mapping if absent (idempotent, startup-safe).

        For Postgres this is the ranker-specific keyword index on `chunk.text`
        (`RETRIEVAL__TEXT_RANKER`); the table and portable indexes come from
        migrations.
        """
