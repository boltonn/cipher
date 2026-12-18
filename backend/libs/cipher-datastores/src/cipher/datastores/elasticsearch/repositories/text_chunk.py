"""Text chunk repository — Elasticsearch operations for the unified document+email index.

One flat ES document per chunk, discriminated by `filetype_group`, so
"search everything" is a single query rather than a federated one across
separate indices. A hit is validated back into `ScoredDocumentTextChunk` or
`ScoredEmailTextChunk` by its `filetype_group` field.
"""

import asyncio
import re

from elastic_transport import ObjectApiResponse
from loguru import logger
from tqdm import tqdm

from cipher.datastores.elasticsearch.mappings import AnalyzerName, build_text_chunk_mapping
from cipher.datastores.elasticsearch.read_model import bool_query, distinct_count, terms
from cipher.datastores.elasticsearch.utils import PaginatedResponse, paginate
from cipher.datastores.vector_search import RESCORE_OVERSAMPLE
from cipher.schemas.content.document import ScoredDocumentTextChunk
from cipher.schemas.content.email import ScoredEmailTextChunk
from cipher.schemas.content.results import FileSearchResult, ScoredTextChunk
from cipher.schemas.content.search import (
    ChunkFilters,
    ChunkHybridSearchRequest,
    ChunkSemanticSearchRequest,
    ChunkSortField,
    ChunkTextSearchRequest,
    TextChunk,
)
from elasticsearch import AsyncElasticsearch, NotFoundError

DEFAULT_INDEX = "text_chunks"

# Vectors are indexed/searchable for kNN but never worth paying to transfer
# back out to a caller that already has the chunk.
_EXCLUDE_EMBEDDING_SOURCE = {"excludes": ["embedding"]}

# FileSearchResult / ScoredTextChunk now live in cipher-schemas
# (`content/results.py`) so every retrieval backend shares one result contract;
# imported above and re-exported via __all__ for existing importers.
_MODEL_BY_FILETYPE_GROUP: dict[str, type[ScoredTextChunk]] = {
    "document": ScoredDocumentTextChunk,
    "image": ScoredDocumentTextChunk,
    "email": ScoredEmailTextChunk,
}

# Matching chunks are capped per text (via `collapse`'s `inner_hits`) so one
# huge text that matches everywhere can't blow up a response -- generous
# enough that any real "step through the matches" UI never notices the cap.
_MAX_MATCHES_PER_FILE = 50

__all__ = ["ElasticsearchTextChunkRepository", "FileSearchResult", "ScoredTextChunk"]


def _build_chunk_filters(filters: ChunkFilters) -> list[dict]:
    clauses: list[dict] = []
    """The filters on the chunk document itself; copy-level ones are pre-filters over every copy's labels.

    A chunk is shared by every copy of its text, so `dataset_ids`, `filetype_groups`, `filetypes` and `tags`
    hold every copy's values (that one copy holds all requested labels is checked by the caller).
    """
    if filters.dataset_id is not None:
        clauses.append({"term": {"dataset_ids": filters.dataset_id}})
    if filters.dataset_ids is not None:
        clauses.append({"terms": {"dataset_ids": filters.dataset_ids}})
    if filters.tags:
        clauses.append({"terms": {"tags": filters.tags}})
    if filters.filetype_groups or filters.filetypes:
        clauses.append(
            bool_query(
                should=[*terms("filetype_groups", filters.filetype_groups), *terms("filetypes", filters.filetypes)],
                minimum_should_match=1,
            )
        )
    if filters.languages:
        clauses.append({"terms": {"language": filters.languages}})
    # Every listed entity id must be present (AND); the type/subtype lists are OR.
    for entity_id in filters.entity_ids or []:
        clauses.append({"term": {"entity_ids": entity_id}})
    if filters.entity_types:
        clauses.append({"terms": {"entity_types": filters.entity_types}})
    if filters.selector_types:
        clauses.append({"terms": {"selector_types": filters.selector_types}})
    if filters.selector_subtypes:
        clauses.append({"terms": {"selector_subtypes": filters.selector_subtypes}})
    return clauses


def _sort_clause(sort_by: ChunkSortField, sort_order: str) -> list[dict] | None:
    if sort_by == ChunkSortField.SCORE:
        return None  # BM25/kNN already rank by score with no explicit sort clause needed.
    return [{sort_by.value: {"order": sort_order}}]


def _bm25_text_query(query: str) -> dict:
    """BM25 match against a chunk's text, its English (`text_translated`), or its file's title (first chunk only).

    `title` is denormalized identically onto every chunk of a file (for
    display), so matching it the same way as `text` would make a title match
    (e.g. searching a document by its own name) a "hit" on every one of that
    file's chunks -- including chunks with no on-topic text of their own to
    show or highlight. Restricting the title path to chunk 0 gives a title
    match exactly one representative hit per file instead.
    """
    return {
        "bool": {
            "should": [
                {"match": {"text": query}},
                {"match": {"text_translated": query}},
                {"bool": {"must": [{"match": {"title": query}}, {"term": {"chunk_index": 0}}]}},
            ],
            "minimum_should_match": 1,
        }
    }


def _knn_clause(
    embedding: list[float],
    k: int,
    num_candidates: int,
    min_similarity: float | None,
    filters: list[dict],
    *,
    rescore_oversample: float = RESCORE_OVERSAMPLE,
) -> dict:
    """Size `k` to cover through the end of the requested page (`offset + limit`), not just `limit`.

    kNN's ranked candidate list is exactly `k` long, and `from` then slices
    into it, so a `k` sized to only one page's worth leaves nothing for `from`
    to slice into past page 1.
    """
    knn: dict = {
        "field": "embedding",
        "query_vector": embedding,
        "k": k,
        "num_candidates": max(num_candidates, k),
        "rescore_vector": {"oversample": rescore_oversample},
    }
    if filters:
        knn["filter"] = {"bool": {"filter": filters}}
    if min_similarity is not None:
        knn["similarity"] = min_similarity
    return knn


# The `text`/`title` highlight clause both BM25-backed searches attach --
# fragments come back with the matched terms wrapped in these tags, which
# `_matched_terms` then extracts so callers get bare words/phrases.
_HIGHLIGHT_CLAUSE = {"fields": {"text": {}, "text_translated": {}, "title": {}}}
_HIGHLIGHT_TAG_RE = re.compile(r"<em>(.*?)</em>")


def _matched_terms(hit: dict) -> list[str]:
    fragments = (f for frags in hit.get("highlight", {}).values() for f in frags)
    # Case-insensitive dedupe: analyzed matches come back in every casing the
    # document used ("Agreement"/"AGREEMENT"), but consumers highlight
    # case-insensitively, so one casing per term is enough.
    unique = {m.casefold(): m for f in fragments for m in _HIGHLIGHT_TAG_RE.findall(f)}
    return list(unique.values())


def _from_hit(hit: dict) -> ScoredTextChunk:
    source = hit["_source"]
    model = _MODEL_BY_FILETYPE_GROUP[source["filetype_group"]]
    score = hit.get("_score") or hit.get("_knn_score") or 1.0
    return model.model_validate({**source, "id": hit["_id"], "score": score, "highlights": _matched_terms(hit)})


# Distinct-text total for pagination, computed by the same query that
# collapses the hits -- a caller needs "how many texts matched", not "how
# many chunks matched" (`hits.total`), which `collapse` alone doesn't give.
RRF_K = 60
"""Reciprocal-rank-fusion constant for hybrid search (the same as Postgres's `_RRF_K`)."""

_FILE_COUNT_AGG = {"file_count": {"cardinality": {"field": "text_id"}}}


def _collapse_clause(highlight: bool) -> dict:
    # No explicit `sort`: leaving `inner_hits` ranked by relevance (its
    # default) keeps each chunk's real `_score` -- sorting by `chunk_index`
    # instead would score every non-representative chunk `null` (ES doesn't
    # compute a relevance score for a sorted hit), which `_from_hit` would
    # then read as a fake 1.0. Reading order is restored in Python afterward
    # (`_file_result_from_hit`), after real scores are already captured.
    inner_hits: dict = {
        "name": "matches",
        "size": _MAX_MATCHES_PER_FILE,
        "_source": _EXCLUDE_EMBEDDING_SOURCE,
    }
    if highlight:
        inner_hits["highlight"] = _HIGHLIGHT_CLAUSE
    return {"field": "text_id", "inner_hits": inner_hits}


def _file_result_from_hit(hit: dict) -> FileSearchResult:
    """Build one text's `FileSearchResult` from its collapsed top-level hit (shown through its earliest copy).

    `collapse`'s representative doc (this hit) is the file's best match by
    construction (it's what the outer query sorts by), but `inner_hits`'
    own `size` cap -- relevance-ranked, not reading-order -- can leave it out
    of `chunks` for a file with more matches than the cap. Merged back in
    explicitly so `top_chunk_id` always resolves within `chunks`.

    Note for kNN (`search_semantic`): a collapsed group's `inner_hits` don't
    get a real per-doc kNN score (ES has no per-doc kNN rescore inside
    `inner_hits`), so every chunk but the representative one falls back to
    `_from_hit`'s placeholder score -- only `top_score` is trustworthy there.
    """
    top_chunk = _from_hit(hit)
    inner_hits = hit["inner_hits"]["matches"]["hits"]
    chunks = [_from_hit(h) for h in inner_hits["hits"]]
    if not any(c.id == top_chunk.id for c in chunks):
        chunks.append(top_chunk)
    chunks.sort(key=lambda c: c.chunk_index)
    return FileSearchResult(
        file_id=top_chunk.file_id or top_chunk.text_id,
        top_score=top_chunk.score,
        top_chunk_id=top_chunk.id,
        match_count=inner_hits["total"]["value"],
        chunks=chunks,
    )


class ElasticsearchTextChunkRepository:
    """Elasticsearch CRUD/search over the unified document+email chunk index."""

    def __init__(self, client: AsyncElasticsearch, index: str = DEFAULT_INDEX):
        self.client = client
        self.index = index

    async def create_index(self, embedding_size: int, text_analyzer: AnalyzerName = AnalyzerName.ENGLISH) -> bool:
        """Create the index if it does not already exist."""
        if await self.client.indices.exists(index=self.index):
            return False

        resp = await self.client.indices.create(
            index=self.index,
            body=build_text_chunk_mapping(embedding_size=embedding_size, text_analyzer=text_analyzer),
        )
        if not resp.get("acknowledged", False):
            logger.error(f"Failed to create Elasticsearch index '{self.index}': {resp}")
            return False
        logger.success(f"Created Elasticsearch index '{self.index}'")
        return True

    async def delete_index(self) -> bool:
        """Delete the index."""
        resp = await self.client.indices.delete(
            index=self.index, ignore_unavailable=True, master_timeout="5m", timeout="5m"
        )
        return resp.get("acknowledged", False)

    async def get_by_id(self, chunk_id: str) -> ScoredTextChunk | None:
        """Get a single chunk by its ES document ID."""
        try:
            resp: ObjectApiResponse = await self.client.get(index=self.index, id=chunk_id, source_excludes="embedding")
        except NotFoundError:
            return None
        return _from_hit({"_id": resp["_id"], "_source": resp["_source"]})

    async def delete(self, chunk_id: str) -> bool:
        """Delete a chunk by its ES document ID."""
        try:
            await self.client.delete(index=self.index, id=chunk_id, refresh=True)
            return True
        except NotFoundError:
            return False

    async def delete_by_dataset_id(self, dataset_id: str) -> int:
        """Delete every chunk of a text the dataset holds, shared ones too (e.g. before a re-embed).

        `ignore_unavailable=True` so this is a no-op rather than an error
        when the index hasn't been created yet (a dataset with no
        documents/emails ever extracted/embedded). `conflicts="proceed"` for
        a version conflict is a doc already gone -- an aborted purge here left
        reset-text half-done (chunks partially deleted, enrichments never
        cleared).
        """
        resp = await self.client.delete_by_query(
            index=self.index,
            body={"query": {"term": {"dataset_ids": dataset_id}}},
            refresh=True,
            ignore_unavailable=True,
            conflicts="proceed",
        )
        return resp.get("deleted", 0)

    async def count(self, filters: ChunkFilters | None = None) -> int:
        """Count chunk documents, optionally filtered."""
        clauses = _build_chunk_filters(filters) if filters else []
        query = {"bool": {"filter": clauses}} if clauses else {"match_all": {}}
        resp = await self.client.count(index=self.index, body={"query": query})
        return resp["count"]

    async def search_text(
        self, request: ChunkTextSearchRequest, *, extra_filter: dict | None = None
    ) -> PaginatedResponse[FileSearchResult]:
        """BM25 search over chunk text/title, grouped by file.

        An empty query has no terms for BM25 to match against (and ES would
        just return zero hits), so it falls back to `match_all` -- lets a
        caller browse the (optionally filtered) index before typing anything.
        Score is meaningless for a match_all browse (every hit ties at 1.0),
        so browsing always sorts by date regardless of what was requested.

        Grouping happens via `collapse` in the query itself, not by
        re-aggregating a flat chunk list after the fact: a page is always
        exactly `limit` files (never a chunk-dependent count that then
        collapses down to fewer), and `total` is a real distinct-file count
        (a cardinality agg over this same query) instead of a chunk count.

        `extra_filter` is an additional query-DSL clause ANDed into the filter
        context -- the filters `ElasticsearchChunkRetrievalRepository` applies itself
        (entities, correspondence, dates, source tags).
        """
        clauses = _build_chunk_filters(request.filters)
        if extra_filter:
            clauses.append(extra_filter)
        is_browsing = not request.query.strip()
        text_query = {"match_all": {}} if is_browsing else _bm25_text_query(request.query)
        sort_by = ChunkSortField.DATE if is_browsing else request.sort_by
        body: dict = {
            "query": {
                "bool": {
                    "must": [text_query],
                    "filter": clauses,
                }
            },
            "from": request.offset,
            "size": request.limit,
            "_source": _EXCLUDE_EMBEDDING_SOURCE,
            "highlight": _HIGHLIGHT_CLAUSE,
            "collapse": _collapse_clause(highlight=True),
            "aggs": _FILE_COUNT_AGG,
        }
        sort = _sort_clause(sort_by, request.sort_order)
        if sort:
            body["sort"] = sort

        resp = await self.client.search(index=self.index, body=body)
        # `cardinality` estimates; a text match or browse can reach tens of thousands of files.
        total = await distinct_count(self.client, self.index, query=body["query"], field_name="text_id")
        return paginate(
            data=[_file_result_from_hit(hit) for hit in resp["hits"]["hits"]],
            total=total,
            page=request.page,
            limit=request.limit,
        )

    async def search_semantic(
        self, request: ChunkSemanticSearchRequest, *, extra_filter: dict | None = None
    ) -> PaginatedResponse[FileSearchResult]:
        """KNN search over chunk embeddings, grouped by file.

        Comparing raw kNN scores across filetype groups with very different
        typical chunk lengths is a known caveat -- callers wanting apples-
        to-apples ranking across documents and emails should filter to one
        `filetype_group` or normalize scores themselves before merging.

        `total` here is a floor, not exact: kNN only ever ranks within its
        requested candidate pool (`k`), so the cardinality agg only sees
        distinct files inside that pool, not the whole index. See `search_text`
        for what `extra_filter` is for.
        """
        clauses = _build_chunk_filters(request.filters)
        if extra_filter:
            clauses.append(extra_filter)
        knn = _knn_clause(
            embedding=request.embedding,
            k=request.offset + request.limit,
            num_candidates=request.num_candidates,
            min_similarity=request.min_similarity,
            filters=clauses,
        )
        resp = await self.client.search(
            index=self.index,
            body={
                "knn": knn,
                "from": request.offset,
                "size": request.limit,
                "_source": _EXCLUDE_EMBEDDING_SOURCE,
                "collapse": _collapse_clause(highlight=False),
                "aggs": _FILE_COUNT_AGG,
            },
        )
        return paginate(
            data=[_file_result_from_hit(hit) for hit in resp["hits"]["hits"]],
            total=resp["aggregations"]["file_count"]["value"],
            page=request.page,
            limit=request.limit,
        )

    async def search_hybrid(
        self, request: ChunkHybridSearchRequest, *, extra_filter: dict | None = None
    ) -> PaginatedResponse[FileSearchResult]:
        """Hybrid search grouped by text: BM25 and kNN run as two searches, fused here by reciprocal rank.

        Elasticsearch's own `rrf` retriever needs a paid license, so the fusion is done client-side, as Postgres
        does it in SQL: each text scores `1 / (RRF_K + rank)` per leg it appears in. Both legs rank a fixed
        `num_candidates` texts (not `offset + limit`), so pages stay slices of one ranking. A text keeps the
        BM25 leg's hit when it has one, for its highlights. See `search_text` for what `extra_filter` is for.
        """
        clauses = _build_chunk_filters(request.filters)
        if extra_filter:
            clauses.append(extra_filter)
        window = request.num_candidates
        knn = _knn_clause(
            embedding=request.embedding,
            k=window,
            num_candidates=window,
            min_similarity=request.min_similarity,
            filters=clauses,
        )
        shared = {"size": window, "_source": _EXCLUDE_EMBEDDING_SOURCE, "collapse": _collapse_clause(highlight=True)}
        text_leg, knn_leg = await asyncio.gather(
            self.client.search(
                index=self.index,
                body={
                    "query": {"bool": {"must": [_bm25_text_query(request.query)], "filter": clauses}},
                    "highlight": _HIGHLIGHT_CLAUSE,
                    **shared,
                },
            ),
            self.client.search(index=self.index, body={"knn": knn, **shared}),
        )
        scores: dict[str, float] = {}
        hits: dict[str, dict] = {}
        for leg in (text_leg, knn_leg):
            for rank, hit in enumerate(leg["hits"]["hits"], start=1):
                text_id = hit["_source"]["text_id"]
                scores[text_id] = scores.get(text_id, 0.0) + 1.0 / (RRF_K + rank)
                hits.setdefault(text_id, hit)
        ranked = sorted(scores, key=lambda text_id: (-scores[text_id], text_id))
        page = ranked[request.offset : request.offset + request.limit]
        return paginate(
            data=[_file_result_from_hit({**hits[text_id], "_score": scores[text_id]}) for text_id in page],
            total=len(ranked),
            page=request.page,
            limit=request.limit,
        )

    async def _send_batch(self, batch: list[TextChunk]) -> tuple[int, int]:
        operations = []
        for chunk in batch:
            operations.append({"index": {"_index": self.index, "_id": str(chunk.id)}})
            operations.append(chunk.model_dump(exclude={"id"}, by_alias=False, mode="json"))

        resp = await self.client.bulk(operations=operations, refresh=False, timeout=-1)
        failed_items = [item["index"] for item in resp["items"] if item["index"]["status"] not in (200, 201)]
        if failed_items:
            # One reason per distinct error (not one line per doc) -- a bad batch is
            # usually one root cause repeated across many chunks, so this is enough
            # to diagnose without flooding the log.
            reasons = {item["error"]["reason"] for item in failed_items if "error" in item}
            for reason in reasons:
                logger.error(
                    f"Chunk index failure ({sum(1 for i in failed_items if i.get('error', {}).get('reason') == reason)}x): {reason}"
                )
        return len(resp["items"]) - len(failed_items), len(failed_items)

    async def bulk_index(
        self, chunks: list[TextChunk], batch_size: int = 100, show_progress: bool = True
    ) -> tuple[int, int]:
        """Bulk index document/email chunks with internal batching. Returns (indexed, failed).

        `show_progress=False` for callers that already track their own
        higher-level progress bar (e.g. embed_text_workflow) -- a fresh bar
        per call here would otherwise repaint over that one.
        """
        total_indexed = 0
        total_failed = 0

        batches = range(0, len(chunks), batch_size)
        if show_progress:
            batches = tqdm(batches, desc=f"Indexing to {self.index}", unit=" batch")

        for i in batches:
            batch = chunks[i : i + batch_size]
            indexed, failed = await self._send_batch(batch)
            total_indexed += indexed
            total_failed += failed

        await self.client.indices.refresh(index=self.index)
        return total_indexed, total_failed

    async def attach_chunk_entities(self, updates: dict[str, dict], batch_size: int = 500) -> tuple[int, int]:
        """Overwrite the denormalized entity fields on existing chunk docs. Returns (updated, failed).

        `updates` maps chunk id -> a dict of `entity_ids` / `entity_types` /
        `selector_types` / `selector_subtypes` / `mention_count`. Pass empty
        lists / 0 to clear a chunk that no longer has mentions. Chunks not in
        `updates` are left untouched.
        """
        ids = list(updates)
        updated = failed = 0
        for i in range(0, len(ids), batch_size):
            operations: list[dict] = []
            for chunk_id in ids[i : i + batch_size]:
                operations.append({"update": {"_index": self.index, "_id": chunk_id}})
                operations.append({"doc": updates[chunk_id]})
            if not operations:
                continue
            resp = await self.client.bulk(operations=operations, refresh=False, timeout=-1)
            for item in resp["items"]:
                result = item["update"]
                if result["status"] in (200, 201):
                    updated += 1
                elif result["status"] == 404:
                    pass  # chunk gone (file re-extracted); nothing to sync
                else:
                    failed += 1
                    logger.error(f"attach_chunk_entities failed for {result['_id']}: {result.get('error')}")
        await self.client.indices.refresh(index=self.index)
        return updated, failed
