"""Chunk retrieval on Elasticsearch: BM25 / kNN (BBQ) / RRF over `cipher-chunks`, projected from Postgres `chunk`.

Chunks are written once, to Postgres (`embed-text`); `cipher sync-search` projects them here. Each
document is the chunk as Postgres search returns it (its file's extracted-text metadata included),
its BBQ-indexed embedding, and what the filters need, so every filter is a plain term filter:

- the chunk's mentions: `entity_ids`, `entity_types`, `selector_types`, `selector_subtypes`;
- its file's current `tags`, `source_tags` and `message_states`;
- its email's header parties: `sender_ids`, `recipient_ids`, `participant_ids`;
- `date_content`, the file's content date.

Filters follow the Postgres semantics: every listed entity, entity type and selector type / subtype
must be mentioned in the chunk; a graph expansion and each entity group match files mentioning any of
their entities. See docs/search.md.
"""

from datetime import UTC, datetime, time, timedelta
from enum import Enum
from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.retrieval import ChunkRetrievalRepository, ChunkSpan
from cipher.datastores.elasticsearch.read_model import (
    KEYWORD,
    NOT_INDEXED,
    TEXT_ANALYZERS,
    TEXT_FIELD,
    IndexSpec,
    bool_query,
    ensure_index,
    mget_sources,
    scan_sources,
    terms,
    vector,
)
from cipher.datastores.elasticsearch.repositories.text_chunk import ElasticsearchTextChunkRepository
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.postgres.repositories.chunk_retrieval import scored_chunk
from cipher.datastores.postgres.tables.chunk import CHUNK_EMBEDDING_DIMENSION
from cipher.schemas._base.common import PaginatedResponse
from cipher.schemas.content.search import (
    ChunkFilters,
    ChunkHybridSearchRequest,
    ChunkSemanticSearchRequest,
    ChunkTextSearchRequest,
    RetrievalMode,
    RetrievalQuery,
    SourceValueCount,
    TextChunk,
)
from cipher.schemas.graph.ontology import EntityType, SelectorSubtype, SelectorType
from elasticsearch import AsyncElasticsearch

_GRAPH_EXPAND_FILTER_CAP = 10_000

CHUNKS = IndexSpec(
    name="chunks",
    analyzers=TEXT_ANALYZERS,
    properties={
        "text": TEXT_FIELD,
        "text_translated": TEXT_FIELD,
        "title": TEXT_FIELD,
        "embedding": vector(CHUNK_EMBEDDING_DIMENSION),
        "chunk_index": {"type": "integer"},
        "start_offset": {"type": "integer"},
        "end_offset": {"type": "integer"},
        "date_content": {"type": "date_nanos"},
        "attachments": NOT_INDEXED,
        "recipients": NOT_INDEXED,
        "sent_to": NOT_INDEXED,
        "cc": NOT_INDEXED,
        "bcc": NOT_INDEXED,
        "sent_from": NOT_INDEXED,
        "headers": NOT_INDEXED,
        "metadata": NOT_INDEXED,
        **{name: KEYWORD for name in ("entity_ids", "entity_types", "selector_types", "selector_subtypes")},
        **{
            name: KEYWORD
            for name in ("sender_ids", "recipient_ids", "participant_ids", "source_tags", "message_states")
        },
    },
)

_CHUNKS = """
SELECT c.*, c.embedding::real[] AS embedding_values FROM chunk c WHERE c.id = ANY(:ids)
"""
_META = """
SELECT t.file_id, t.metadata - 'tables' - 'document_structure' AS meta FROM extracted_text t
WHERE t.file_id = ANY(:files)
"""
_FILES = "SELECT id, filename, filetype, tags, source_tags, message_states FROM file WHERE id = ANY(:files)"
_MENTIONS = """
SELECT chunk_id, array_agg(DISTINCT entity_id) FILTER (WHERE entity_id IS NOT NULL) AS entity_ids,
       array_agg(DISTINCT entity_type) FILTER (WHERE entity_type IS NOT NULL) AS entity_types,
       array_agg(DISTINCT selector_type) FILTER (WHERE selector_type IS NOT NULL) AS selector_types,
       array_agg(DISTINCT selector_subtype) FILTER (WHERE selector_subtype IS NOT NULL) AS selector_subtypes
FROM mention WHERE chunk_id = ANY(:ids) GROUP BY chunk_id
"""
_PARTIES = r"""
SELECT file_id,
       array_agg(DISTINCT entity_id) FILTER (WHERE field_path ~ '^header\.(from|sender)') AS sender_ids,
       array_agg(DISTINCT entity_id) FILTER (WHERE field_path ~ '^header\.(to|cc|bcc)\[') AS recipient_ids,
       array_agg(DISTINCT entity_id) AS participant_ids
FROM mention WHERE file_id = ANY(:files) AND field_path LIKE 'header.%' AND entity_id IS NOT NULL
GROUP BY file_id
"""


def _values(names: list[str] | None, enum: type[Enum]) -> list[str]:
    """Enum member names (as SQL returns them) to the values documents store."""
    return sorted(enum[name].value for name in names or [])


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = (await session.execute(text(_CHUNKS), {"ids": ids})).mappings().all()
    files = sorted({row["file_id"] for row in rows})
    meta = {r.file_id: r.meta or {} for r in (await session.execute(text(_META), {"files": files})).all()}
    owners = {r.id: r for r in (await session.execute(text(_FILES), {"files": files})).all()}
    for file_id, owner in owners.items():
        meta[file_id] = {"filename": owner.filename, "filetype": owner.filetype, **meta.get(file_id, {})}
    mentions = {r.chunk_id: r for r in (await session.execute(text(_MENTIONS), {"ids": ids})).all()}
    parties = {r.file_id: r for r in (await session.execute(text(_PARTIES), {"files": files})).all()}
    docs = []
    for row in rows:
        chunk = scored_chunk(dict(row), meta.get(row["file_id"], {}), 0.0, [])
        found, owner, party = mentions.get(row["id"]), owners.get(row["file_id"]), parties.get(row["file_id"])
        doc = chunk.model_dump(mode="json", exclude={"score", "mention_spans", "highlights"})
        doc.update(
            embedding=row["embedding_values"],
            date_content=row["date_content"].isoformat() if row["date_content"] else None,
            entity_ids=sorted(found.entity_ids or []) if found else [],
            entity_types=_values(found.entity_types if found else None, EntityType),
            selector_types=_values(found.selector_types if found else None, SelectorType),
            selector_subtypes=_values(found.selector_subtypes if found else None, SelectorSubtype),
            tags=owner.tags or [] if owner else [],
            source_tags=owner.source_tags or [] if owner else [],
            message_states=owner.message_states or [] if owner else [],
            sender_ids=sorted(party.sender_ids or []) if party else [],
            recipient_ids=sorted(party.recipient_ids or []) if party else [],
            participant_ids=sorted(party.participant_ids or []) if party else [],
        )
        docs.append((row["id"], doc))
    return docs


_BY_FILE = "SELECT c.id FROM chunk c WHERE c.file_id IN ({files})"

CHUNK_PROJECTION = Projection(
    spec=CHUNKS,
    repository="chunk_retrieval",
    build=_build,
    all_ids_sql="SELECT id FROM chunk",
    dataset_ids_sql="SELECT id FROM chunk WHERE dataset_id = :dataset_id",
    changed_sql=(
        "SELECT id FROM chunk WHERE date_updated > :since",
        "SELECT DISTINCT chunk_id FROM mention WHERE date_updated > :since",
        _BY_FILE.format(files="SELECT id FROM file WHERE date_updated > :since"),
        _BY_FILE.format(files="SELECT file_id FROM extracted_text WHERE date_last_updated > :since"),
        _BY_FILE.format(files="SELECT file_id FROM mention WHERE field_path LIKE 'header.%' AND date_updated > :since"),
    ),
    tables=frozenset({"chunk", "mention", "file", "extracted_text"}),
)


class ElasticsearchChunkRetrievalRepository(ChunkRetrievalRepository):
    """Chunk search over `cipher-chunks`; a graph expansion walks the configured `graph` repository."""

    def __init__(
        self,
        *,
        client: AsyncElasticsearch,
        graph_repo=None,  # noqa: ANN001 -- a GraphRepository
        graph_expand_entity_cap: int = _GRAPH_EXPAND_FILTER_CAP,
        **_: object,
    ):
        self.client = client
        self.index = CHUNKS.alias
        self.es = ElasticsearchTextChunkRepository(client=client, index=self.index)
        self.graph_repo = graph_repo
        self.graph_expand_entity_cap = graph_expand_entity_cap

    @override
    async def ensure_schema(self) -> None:
        await ensure_index(self.client, CHUNKS)

    @override
    async def delete_by_dataset_id(self, dataset_id: str) -> int:
        response = await self.client.delete_by_query(
            index=self.index,
            query=bool_query(filters=[{"term": {"dataset_id": dataset_id}}, {"term": {"is_summary": False}}]),
            refresh=True,
            ignore_unavailable=True,
            conflicts="proceed",
        )
        return response.get("deleted", 0)

    @override
    async def spans_for_file(self, file_id: str) -> list[ChunkSpan]:
        found = bool_query(
            filters=[
                bool_query(
                    should=[{"term": {"file_id": file_id}}, {"term": {"duplicate_file_ids": file_id}}],
                    minimum_should_match=1,
                ),
                {"term": {"is_summary": False}},
            ]
        )
        spans = [
            ChunkSpan(chunk_id=c["id"], start_offset=c["start_offset"], end_offset=c["end_offset"])
            async for c in scan_sources(
                self.client, self.index, query=found, includes=["id", "start_offset", "end_offset"]
            )
        ]
        return sorted(spans, key=lambda span: (span.start_offset, span.chunk_id))

    @override
    async def summary_for(self, *, dataset_id: str, sha256: str) -> TextChunk | None:
        from cipher.datastores.elasticsearch.repositories.text_chunk import _from_hit

        response = await self.client.search(
            index=self.index,
            query=bool_query(
                filters=[
                    {"term": {"dataset_id": dataset_id}},
                    {"term": {"sha256": sha256}},
                    {"term": {"is_summary": True}},
                ]
            ),
            sort=[{"id": "asc"}],
            size=1,
            source_excludes=["embedding"],
        )
        hits = response["hits"]["hits"]
        return _from_hit(hits[0]) if hits else None

    async def _mention_files(self, filters: list[dict], dataset_id: str | None) -> list[str]:
        from cipher.datastores.elasticsearch.read_model import distinct_values
        from cipher.datastores.elasticsearch.repositories.mention import MENTIONS

        scope = [
            *filters,
            {"exists": {"field": "file_id"}},
            *([{"term": {"dataset_id": dataset_id}}] if dataset_id else []),
        ]
        return await distinct_values(self.client, MENTIONS.alias, query=bool_query(filters=scope), field_name="file_id")

    async def _files_mentioning(self, entity_ids: list[str], dataset_id: str | None) -> list[str]:
        """Files with a mention resolved to any of `entity_ids`, headers and metadata included."""
        return await self._mention_files(terms("entity_id", entity_ids), dataset_id)

    async def _files_with_values(
        self, values: list[str], dataset_id: str | None, *, provenance: list | None = None
    ) -> list[str]:
        """Files with a mention of every one of `values` (as typed or name-folded), resolved or not."""
        from cipher.datastores.postgres.utils import normalize_name

        found: set[str] | None = None
        for value in dict.fromkeys(values):
            filters = [*terms("normalized_value", sorted({value, normalize_name(value)}))]
            filters += terms("provenance", [p.value for p in provenance] if provenance else None)
            files = set(await self._mention_files(filters, dataset_id))
            found = files if found is None else found & files
        return sorted(found or [])

    async def _identity(self, entity_ids: list[str]) -> list[str]:
        from cipher.datastores.elasticsearch.repositories.emails import _identity

        return sorted({i for entity_id in entity_ids for i in await _identity(self.client, entity_id)})

    async def _filters(self, query: RetrievalQuery) -> list[dict]:
        """Every filter `_build_chunk_filters` doesn't cover, with the Postgres semantics."""
        f: ChunkFilters = query.filters
        clauses: list[dict] = [{"term": {"entity_ids": entity_id}} for entity_id in f.entity_ids or []]
        for field_name, values in (
            ("entity_types", f.entity_types),
            ("selector_types", f.selector_types),
            ("selector_subtypes", f.selector_subtypes),
        ):
            clauses += terms(field_name, [v.value if hasattr(v, "value") else v for v in values] if values else None)
        if query.graph_expand and self.graph_repo:
            expanded = set(query.graph_expand.seed_entity_ids)
            for seed in query.graph_expand.seed_entity_ids:
                graph = await self.graph_repo.traverse(
                    start_entity_id=seed,
                    max_depth=query.graph_expand.max_depth,
                    min_weight=query.graph_expand.min_weight,
                    relationship_types=query.graph_expand.relationship_types,
                    limit=self.graph_expand_entity_cap,
                )
                expanded |= {n.id for n in graph.nodes}
            files = set(await self._files_mentioning(sorted(expanded)[: self.graph_expand_entity_cap], f.dataset_id))
            for name in query.graph_expand.seed_names:
                files |= set(await self._files_with_values([name], f.dataset_id))
            clauses.append({"terms": {"file_id": sorted(files)}})
        for group in f.entity_groups or []:
            clauses.append({"terms": {"file_id": await self._files_mentioning(group, f.dataset_id)}})
        if f.mention_values:
            files = await self._files_with_values(f.mention_values, f.dataset_id, provenance=f.mention_provenance)
            clauses.append({"terms": {"file_id": files}})
        if f.sent_from:
            clauses += terms("sender_ids", await self._identity(f.sent_from))
        if f.sent_to:
            clauses += terms("recipient_ids", await self._identity(f.sent_to))
        for participant in f.participants or []:
            clauses += terms("participant_ids", await self._identity([participant]))
        bounds = {}
        if f.date_from:
            bounds["gte"] = datetime.combine(f.date_from, time(), tzinfo=UTC).isoformat()
        if f.date_to:
            bounds["lt"] = datetime.combine(f.date_to + timedelta(days=1), time(), tzinfo=UTC).isoformat()
        if bounds:
            clauses.append({"range": {"date_content": bounds}})
        for column, include, exclude in (
            ("source_tags", f.source_tags, f.exclude_source_tags),
            ("message_states", f.message_states, f.exclude_message_states),
        ):
            clauses += terms(column, include or None)
            if exclude:
                clauses.append(bool_query(must_not=terms(column, exclude)))
        return clauses

    @override
    async def language_facets(self, *, dataset_ids: list[str] | None) -> list[SourceValueCount]:
        filters = [{"terms": {"dataset_id": dataset_ids}}] if dataset_ids is not None else []
        response = await self.client.search(
            index=self.index,
            query={"bool": {"filter": filters, "must_not": [{"term": {"is_summary": True}}]}},
            size=0,
            aggs={
                "languages": {
                    "terms": {"field": "language", "size": 500, "order": [{"files": "desc"}, {"_key": "asc"}]},
                    "aggs": {"files": {"cardinality": {"field": "file_id"}}},
                }
            },
        )
        return [
            SourceValueCount(value=bucket["key"], file_count=bucket["files"]["value"])
            for bucket in response["aggregations"]["languages"]["buckets"]
        ]

    @override
    async def search(self, query: RetrievalQuery) -> PaginatedResponse:
        clauses = await self._filters(query)
        extra_filter = {"bool": {"filter": clauses}} if clauses else None
        has_text = bool(query.text and query.text.strip())
        has_vec = query.embedding is not None
        mode = query.mode
        if mode == RetrievalMode.KEYWORD and not has_text:
            mode = RetrievalMode.SEMANTIC if has_vec else RetrievalMode.HYBRID
        handled_here = {
            "entity_ids": None,
            "entity_types": None,
            "selector_types": None,
            "selector_subtypes": None,
            "sent_from": None,
            "sent_to": None,
            "participants": None,
            "date_from": None,
            "date_to": None,
        }
        filters = query.filters.model_copy(update=handled_here)
        text = (query.text or "").strip()
        if mode == RetrievalMode.SEMANTIC and has_vec:
            request = ChunkSemanticSearchRequest(
                embedding=query.embedding,
                min_similarity=query.min_similarity,
                filters=filters,
                page=query.page,
                limit=query.limit,
                sort_order=query.sort_order,
            )
            page = await self.es.search_semantic(request, extra_filter=extra_filter)
        elif mode == RetrievalMode.HYBRID and has_vec:
            request = ChunkHybridSearchRequest(
                query=text,
                embedding=query.embedding,
                min_similarity=query.min_similarity,
                filters=filters,
                page=query.page,
                limit=query.limit,
                sort_order=query.sort_order,
            )
            page = await self.es.search_hybrid(request, extra_filter=extra_filter)
        else:
            request = ChunkTextSearchRequest(
                query=text,
                min_similarity=query.min_similarity,
                filters=filters,
                page=query.page,
                limit=query.limit,
                sort_order=query.sort_order,
            )
            page = await self.es.search_text(request, extra_filter=extra_filter)
        return await self._with_file_labels(page)

    async def _with_file_labels(self, page: PaginatedResponse) -> PaginatedResponse:
        """Each result's current tags, source tags and message states, from `cipher-files`."""
        from cipher.datastores.elasticsearch.repositories.file import FILES

        files = await mget_sources(self.client, FILES.alias, [r.file_id for r in page.data])
        for result in page.data:
            if file := files.get(result.file_id):
                result.tags = file.get("tags", [])
                result.source_tags = file.get("source_tags", [])
                result.message_states = file.get("message_states", [])
        return page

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
