"""Shared chunk-retrieval tuning (`RETRIEVAL__*`); which backend serves it is `DATASTORE__*`.

Lives here (not in the backend package) so orchestration workflows can read the
same config without depending on the API. See docs/retrieval-architecture.md.
"""

from enum import StrEnum

from pydantic import BaseModel, Field, model_validator


class TextRanker(StrEnum):
    """Keyword-ranking engine for the Postgres retrieval backend.

    `core` = built-in `tsvector` (+ `unaccent`), always available. `bigm` adds a
    `pg_bigm` bigram index for CJK/Farsi. `pgroonga` / `pg_search` are heavier
    extensions with near-BM25 multilingual ranking. A missing extension downgrades
    one rung -- see `GET /search/config`. `docs/postgres-extensions.md`.
    """

    CORE = "core"
    BIGM = "bigm"
    PGROONGA = "pgroonga"
    PG_SEARCH = "pg_search"


class RetrievalConfig(BaseModel):
    """How chunk search ranks and expands. A `retrieval` field on a settings class, so ``RETRIEVAL__*``."""

    text_ranker: TextRanker = Field(
        TextRanker.PG_SEARCH,
        description="Keyword ranker for the postgres backend; ignored for elasticsearch. "
        "Default pg_search (ICU tokenizer, BM25) -- built into the ParadeDB image.",
    )
    graph_expand_entity_cap: int = Field(
        10_000, description="Max entities a graph_expand may fan out to before the filter is truncated"
    )

    @model_validator(mode="before")
    @classmethod
    def _backend_moved(cls, data: object) -> object:
        if isinstance(data, dict) and "backend" in data:
            raise ValueError(
                'RETRIEVAL__BACKEND moved: set DATASTORE__OVERRIDES=\'{"chunk_retrieval": "elasticsearch"}\' '
                "(or DATASTORE__BACKEND for every repository). See docs/elasticsearch-read-model.md."
            )
        return data
