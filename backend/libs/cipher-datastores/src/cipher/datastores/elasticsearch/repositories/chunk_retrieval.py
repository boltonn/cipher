"""Chunk retrieval on Elasticsearch: BM25 / kNN (BBQ) / RRF over `cipher-chunks`, projected from Postgres `chunk`.

Chunks are written once, to Postgres (`embed-text`); `cipher sync-search` projects them here. A chunk is a
slice of a text shared by every copy (file) and dataset holding it: one document per chunk, shown through
the text's earliest copy, with its BBQ-indexed embedding and what the filters need as keyword arrays:

- `text_id` (or, for a summary of a file without text, `sha256`), `content_key` (whichever is set: what
  results group by), `dataset_ids`, `filetype_groups`, and every copy's `filetypes` and content `tags`;
- the chunk's mentions: `entity_ids`, `entity_types`, `selector_types`, `selector_subtypes`;
- the copy-level fields as Postgres keeps them on the chunk row (unions over the copies, `*_all` on every
  copy): `sender_addresses`, `recipient_addresses`, `source_tags(_all)`, `message_states(_all)` and
  `date_content_min` / `date_content_max`.

Filters follow the Postgres semantics: every listed entity, entity type and selector type / subtype must be
mentioned in the chunk; a graph expansion and each entity group match texts mentioning any of their
entities; a person filter matches their addresses; one copy meeting every copy-level filter at once is
checked on the page in Postgres. See docs/search.md.
"""

from datetime import UTC, datetime, time, timedelta
from enum import Enum
from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.retrieval import ChunkRetrievalRepository, ChunkSpan
from cipher.datastores.elasticsearch.indices import CHUNKS
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    ensure_index,
    scan_sources,
    terms,
)
from cipher.datastores.elasticsearch.repositories.text_chunk import ElasticsearchTextChunkRepository, _from_hit
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.postgres.repositories.chunk_retrieval import (
    any_mention_lists,
    copies_of,
    exact_copy_texts,
    exclusion_texts,
    file_key,
    has_copy_filter,
    matches_all_mentions,
    party_addresses,
    scored_chunk,
    shown_copies,
    structure_texts,
    texts_mentioning,
    to_text_ids,
)
from cipher.datastores.postgres.repositories.mention import PostgresMentionRepository
from cipher.datastores.postgres.tables.chunk import COPY_ARRAY_COLUMNS
from cipher.schemas._base.common import PaginatedResponse
from cipher.schemas.content.results import PaginatedFileSearchResponse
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


_CHUNKS = """
SELECT c.*, coalesce(c.text_id, c.sha256) AS content_key, c.embedding::real[] AS embedding_values
FROM chunk c WHERE c.id = ANY(:ids)
"""
_COPY_LABELS = f"""
SELECT {file_key()} AS content_key, array_agg(DISTINCT f.filetype) AS filetypes,
       array(SELECT DISTINCT t FROM file g, jsonb_array_elements_text(g.tags) t
             WHERE {file_key("g")} = {file_key()}) AS tags
FROM file f WHERE {copies_of("texts")} GROUP BY 1
"""
_MENTIONS = """
SELECT chunk_id, array_agg(DISTINCT entity_id) FILTER (WHERE entity_id IS NOT NULL) AS entity_ids,
       array_agg(DISTINCT entity_type) FILTER (WHERE entity_type IS NOT NULL) AS entity_types,
       array_agg(DISTINCT selector_type) FILTER (WHERE selector_type IS NOT NULL) AS selector_types,
       array_agg(DISTINCT selector_subtype) FILTER (WHERE selector_subtype IS NOT NULL) AS selector_subtypes
FROM mention WHERE chunk_id = ANY(:ids) GROUP BY chunk_id
"""


def _values(names: list[str] | None, enum: type[Enum]) -> list[str]:
    """Enum member names (as SQL returns them) to the values documents store."""
    return sorted(enum[name].value for name in names or [])


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = (await session.execute(text(_CHUNKS), {"ids": ids})).mappings().all()
    keys = sorted({row["content_key"] for row in rows})
    copies = await shown_copies(session, text_ids=keys, filters=ChunkFilters())
    labels = {r.content_key: r for r in (await session.execute(text(_COPY_LABELS), {"texts": keys})).all()}
    mentions = {r.chunk_id: r for r in (await session.execute(text(_MENTIONS), {"ids": ids})).all()}
    docs = []
    for row in rows:
        chunk = scored_chunk(dict(row), 0.0, [], copy=copies.get(row["content_key"]))
        found, label = mentions.get(row["id"]), labels.get(row["content_key"])
        doc = chunk.model_dump(mode="json", exclude={"score", "mention_spans", "highlights"})
        doc.update(
            content_key=row["content_key"],
            embedding=row["embedding_values"],
            date_content=_iso(row["date_content"]),
            date_content_min=_iso(row["date_content_min"]),
            date_content_max=_iso(row["date_content_max"]),
            filetypes=sorted(label.filetypes or []) if label else [],
            tags=sorted(label.tags or []) if label else [],
            entity_ids=sorted(found.entity_ids or []) if found else [],
            entity_types=_values(found.entity_types if found else None, EntityType),
            selector_types=_values(found.selector_types if found else None, SelectorType),
            selector_subtypes=_values(found.selector_subtypes if found else None, SelectorSubtype),
            **{column: list(row[column] or []) for column in COPY_ARRAY_COLUMNS},
        )
        docs.append((row["id"], doc))
    return docs


_BY_TEXT = "SELECT c.id FROM chunk c WHERE c.text_id IN ({texts})"
_BY_BYTES = "SELECT c.id FROM chunk c WHERE c.sha256 IN ({sha256s})"

CHUNK_PROJECTION = Projection(
    spec=CHUNKS,
    repository="chunk_retrieval",
    build=_build,
    all_ids_sql="SELECT id FROM chunk",
    dataset_ids_sql="SELECT id FROM chunk WHERE dataset_ids @> ARRAY[cast(:dataset_id AS text)]",
    changed_sql=(
        "SELECT id FROM chunk WHERE date_updated > :since",
        "SELECT DISTINCT chunk_id FROM mention WHERE date_updated > :since",
        _BY_TEXT.format(texts="SELECT text_id FROM file WHERE date_updated > :since"),
        _BY_TEXT.format(texts="SELECT id FROM extracted_text WHERE date_last_updated > :since"),
        _BY_BYTES.format(sha256s="SELECT sha256 FROM file WHERE date_updated > :since AND text_id IS NULL"),
    ),
    tables=frozenset({"chunk", "mention", "file", "extracted_text"}),
)


_ONLY_ONE_DATASET = {"script": {"script": {"source": "doc['dataset_ids'].size() == 1"}}}


class ElasticsearchChunkRetrievalRepository(ChunkRetrievalRepository):
    """Chunk search over `cipher-chunks`; a graph expansion walks the configured `graph` repository.

    `session` (Postgres) resolves what lives there: a file to its text, people to their header addresses,
    mention filters to texts, and the copy each hit shows (one copy meeting every copy-level filter).
    """

    def __init__(
        self,
        *,
        client: AsyncElasticsearch,
        session: AsyncSession | None = None,
        graph_repo=None,  # noqa: ANN001 -- a GraphRepository
        graph_expand_entity_cap: int = _GRAPH_EXPAND_FILTER_CAP,
        **_: object,
    ):
        self.client = client
        self.session = session
        self.index = CHUNKS.alias
        self.es = ElasticsearchTextChunkRepository(client=client, index=self.index)
        self.graph_repo = graph_repo
        self.graph_expand_entity_cap = graph_expand_entity_cap

    @property
    def _pg(self) -> AsyncSession:
        if self.session is None:
            raise RuntimeError("Elasticsearch chunk search needs a Postgres session for this filter")
        return self.session

    @override
    async def ensure_schema(self) -> None:
        await ensure_index(self.client, CHUNKS)

    @override
    async def delete_by_dataset_id(self, dataset_id: str) -> int:
        response = await self.client.delete_by_query(
            index=self.index,
            query=bool_query(
                filters=[{"term": {"dataset_ids": dataset_id}}, _ONLY_ONE_DATASET, {"term": {"is_summary": False}}]
            ),
            refresh=True,
            ignore_unavailable=True,
            conflicts="proceed",
        )
        return response.get("deleted", 0)

    @override
    async def delete_text_chunks(self) -> int:
        response = await self.client.delete_by_query(
            index=self.index,
            query=bool_query(filters=[{"term": {"is_summary": False}}]),
            refresh=True,
            ignore_unavailable=True,
            conflicts="proceed",
        )
        return response.get("deleted", 0)

    @override
    async def detach_dataset(self, dataset_id: str) -> int:
        held = {"term": {"dataset_ids": dataset_id}}
        response = await self.client.delete_by_query(
            index=self.index,
            query=bool_query(filters=[held, _ONLY_ONE_DATASET]),
            refresh=True,
            ignore_unavailable=True,
            conflicts="proceed",
        )
        await self.client.update_by_query(
            index=self.index,
            query=held,
            script={"source": "ctx._source.dataset_ids.removeIf(d -> d == params.d)", "params": {"d": dataset_id}},
            refresh=True,
            ignore_unavailable=True,
            conflicts="proceed",
        )
        return response.get("deleted", 0)

    async def _text_of(self, file_id: str) -> str | None:
        return (
            await self._pg.execute(text("SELECT text_id FROM file WHERE id = :f"), {"f": file_id})
        ).scalar_one_or_none()

    async def _key_of(self, file_id: str) -> str | None:
        return (
            await self._pg.execute(text(f"SELECT {file_key()} FROM file f WHERE f.id = :f"), {"f": file_id})
        ).scalar_one_or_none()

    @override
    async def spans_for_file(self, file_id: str) -> list[ChunkSpan]:
        if (text_id := await self._text_of(file_id)) is None:
            return []
        found = bool_query(filters=[{"term": {"text_id": text_id}}, {"term": {"is_summary": False}}])
        spans = [
            ChunkSpan(chunk_id=c["id"], start_offset=c["start_offset"], end_offset=c["end_offset"])
            async for c in scan_sources(
                self.client, self.index, query=found, includes=["id", "start_offset", "end_offset"]
            )
        ]
        return sorted(spans, key=lambda span: (span.start_offset, span.chunk_id))

    @override
    async def summary_for(self, *, content_key: str) -> TextChunk | None:
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=[{"term": {"content_key": content_key}}, {"term": {"is_summary": True}}]),
            size=1,
            source_excludes=["embedding"],
        )
        hits = response["hits"]["hits"]
        return _from_hit(hits[0]) if hits else None

    async def _texts_with_values(
        self, values: list[str], dataset_ids: list[str] | None, *, provenance: list | None = None
    ) -> list[str]:
        sources = await PostgresMentionRepository(session=self._pg).file_ids_for_values(
            dataset_ids=dataset_ids, values=values, provenance=provenance
        )
        return await to_text_ids(self._pg, sources)

    async def _filters(self, query: RetrievalQuery) -> list[dict]:
        """Every filter `_build_chunk_filters` doesn't cover, with the Postgres semantics."""
        f: ChunkFilters = query.filters
        clauses: list[dict] = [
            {"term": {"entity_ids": entity_id}}
            for entity_id in (f.entity_ids if matches_all_mentions(f) else None) or []
        ]
        if (any_lists := await any_mention_lists(self._pg, f)) is not None:
            # any-of: the passage mentions one of the entities, or the file has one of the values
            either = [{"terms": {"entity_ids": list(f.entity_ids)}}] if f.entity_ids else []
            if any_lists[1]:
                either.append({"terms": {"content_key": any_lists[1]}})
            clauses.append(
                bool_query(should=either, minimum_should_match=1) if either else {"terms": {"content_key": []}}
            )
        if (excluded := await exclusion_texts(self._pg, f)) is not None:
            texts, is_dropped = excluded
            clauses.append(
                bool_query(must_not=[{"terms": {"content_key": texts}}])
                if is_dropped
                else {"terms": {"content_key": texts}}
            )
        kinds = [  # entity types and selector types: any of, like filetype groups and filetypes
            clause
            for field_name, values in (("entity_types", f.entity_types), ("selector_types", f.selector_types))
            for clause in terms(field_name, [v.value if hasattr(v, "value") else v for v in values] if values else None)
        ]
        if kinds:
            clauses.append(bool_query(should=kinds, minimum_should_match=1))
        clauses += terms(
            "selector_subtypes",
            [v.value if hasattr(v, "value") else v for v in f.selector_subtypes] if f.selector_subtypes else None,
        )
        if f.file_id:
            clauses.append({"term": {"content_key": await self._key_of(f.file_id) or ""}})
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
            found = set(
                await texts_mentioning(
                    self._pg, entity_ids=sorted(expanded)[: self.graph_expand_entity_cap], dataset_ids=f.dataset_ids
                )
            )
            for name in query.graph_expand.seed_names:
                found |= set(await self._texts_with_values([name], f.dataset_ids))
            clauses.append({"terms": {"content_key": sorted(found)}})
        for group in f.entity_groups or []:
            in_group = await texts_mentioning(self._pg, entity_ids=group, dataset_ids=f.dataset_ids)
            clauses.append({"terms": {"content_key": in_group}})
        if (structured := await structure_texts(self._pg, f)) is not None:
            texts, is_dropped = structured
            clauses.append(
                bool_query(must_not=[{"terms": {"content_key": texts}}])
                if is_dropped
                else {"terms": {"content_key": texts}}
            )
        if f.mention_values and matches_all_mentions(f):
            valued = await self._texts_with_values(f.mention_values, f.dataset_ids, provenance=f.mention_provenance)
            clauses.append({"terms": {"content_key": valued}})
        if f.sent_from:
            clauses.append({"terms": {"sender_addresses": await party_addresses(self._pg, list(f.sent_from))}})
        if f.sent_to:
            clauses.append({"terms": {"recipient_addresses": await party_addresses(self._pg, list(f.sent_to))}})
        for participant in f.participants or []:
            addresses = await party_addresses(self._pg, [participant])
            clauses.append(
                bool_query(
                    should=[{"terms": {"sender_addresses": addresses}}, {"terms": {"recipient_addresses": addresses}}],
                    minimum_should_match=1,
                )
            )
        if f.date_from:
            start = datetime.combine(f.date_from, time(), tzinfo=UTC).isoformat()
            clauses.append({"range": {"date_content_max": {"gte": start}}})
        if f.date_to:
            before = datetime.combine(f.date_to + timedelta(days=1), time(), tzinfo=UTC).isoformat()
            clauses.append({"range": {"date_content_min": {"lt": before}}})
        for column, include, exclude in (
            ("source_tags", f.source_tags, f.exclude_source_tags),
            ("message_states", f.message_states, f.exclude_message_states),
        ):
            clauses += terms(column, include or None)
            if exclude:
                clauses.append(bool_query(must_not=terms(f"{column}_all", exclude)))
        return clauses

    @override
    async def language_facets(self, *, dataset_ids: list[str] | None) -> list[SourceValueCount]:
        filters = [{"terms": {"dataset_ids": dataset_ids}}] if dataset_ids is not None else []
        response = await self.client.search(
            index=self.index,
            query={"bool": {"filter": filters, "must_not": [{"term": {"is_summary": True}}]}},
            size=0,
            aggs={
                "languages": {
                    "terms": {"field": "language", "size": 500, "order": [{"texts": "desc"}, {"_key": "asc"}]},
                    "aggs": {"texts": {"cardinality": {"field": "text_id"}}},
                }
            },
        )
        return [
            SourceValueCount(value=bucket["key"], file_count=bucket["texts"]["value"])
            for bucket in response["aggregations"]["languages"]["buckets"]
        ]

    @override
    async def search(self, query: RetrievalQuery) -> PaginatedFileSearchResponse:
        clauses = await self._filters(query)
        extra_filter = {"bool": {"filter": clauses}} if clauses else None
        has_text = bool(query.text and query.text.strip())
        has_vec = query.embedding is not None
        mode = query.mode
        if mode == RetrievalMode.KEYWORD and not has_text:
            mode = RetrievalMode.SEMANTIC if has_vec else RetrievalMode.HYBRID
        handled_here = {
            "file_id": None,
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
        text_query = (query.text or "").strip()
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
                query=text_query,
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
                query=text_query,
                min_similarity=query.min_similarity,
                filters=filters,
                page=query.page,
                limit=query.limit,
                sort_order=query.sort_order,
            )
            page = await self.es.search_text(request, extra_filter=extra_filter)
        return await self._shown_through_copies(page, query.filters)

    async def _shown_through_copies(
        self, page: PaginatedResponse, filters: ChunkFilters
    ) -> PaginatedFileSearchResponse:
        """Show each text through the copy the reader sees; drop texts no single copy matches the filters on.

        The document's copy fields are unions, so a text can pass them without one copy passing them all;
        such texts leave the page (it can come up short, and `total` is then a ceiling).
        """
        if self.session is None or not page.data:
            return PaginatedFileSearchResponse(data=page.data, total=page.total, page=page.page, limit=page.limit)
        keys = [result.chunks[0].content_key for result in page.data if result.chunks]
        copies = await shown_copies(self.session, text_ids=keys, filters=filters)
        if has_copy_filter(filters):
            passing = await exact_copy_texts(self.session, filters, text_ids=keys)
            copies = {key: copy for key, copy in copies.items() if key in passing}
        kept = []
        for result in page.data:
            copy = copies.get(result.chunks[0].content_key) if result.chunks else None
            if copy is None:
                continue
            result.file_id = copy.file_id
            result.tags, result.source_tags, result.message_states = copy.tags, copy.source_tags, copy.message_states
            for chunk in result.chunks:
                chunk.file_id, chunk.filetype = copy.file_id, copy.filetype
                chunk.copy_count, chunk.dataset_count = copy.copy_count, copy.dataset_count
            kept.append(result)
        return PaginatedFileSearchResponse(
            data=kept, total=page.total, page=page.page, limit=page.limit, total_is_exact=len(kept) == len(page.data)
        )
