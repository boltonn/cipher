"""Index specs, documents and queries shared by the Elasticsearch read-model repositories.

A document is the same `cipher-schemas` model the Postgres repository returns (`model_dump`), plus a
`search` object for derived fields (multilingual name forms, counts, vectors, dataset ids). A
repository reads a hit back with `from_source(hit, Model)`, so both backends return identical
schemas. Each index is `cipher-{name}-{stamp}` behind the alias `cipher-{name}`; a rebuild fills a
new index and swaps the alias. See docs/datastores.md §2.
"""

import re
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from elastic_transport import ListApiResponse

from cipher.datastores.elasticsearch.mappings.analyzers import AnalyzerName, build_analysis
from cipher.datastores.vector_search import RESCORE_OVERSAMPLE, WINDOW
from cipher.schemas._base.base import BaseModel
from cipher.schemas._base.exceptions import ConfigurationError
from elasticsearch import AsyncElasticsearch, NotFoundError
from elasticsearch.helpers import BulkIndexError, async_bulk, async_scan

PREFIX = "cipher-"
_PLUGINS = {
    AnalyzerName.ICU: "analysis-icu",
    AnalyzerName.TRANSLIT: "analysis-icu",
    AnalyzerName.UKRAINIAN: "analysis-icu",
    AnalyzerName.CHINESE: "analysis-smartcn",
}
NAME_ANALYZERS = (AnalyzerName.ICU, AnalyzerName.TRANSLIT, AnalyzerName.AUTOCOMPLETE)
TEXT_ANALYZERS = (
    AnalyzerName.ICU,
    AnalyzerName.ENGLISH,
    AnalyzerName.RUSSIAN,
    AnalyzerName.UKRAINIAN,
    AnalyzerName.CHINESE,
    AnalyzerName.ARABIC,
    AnalyzerName.PERSIAN,
    AnalyzerName.FRENCH,
    AnalyzerName.SPANISH,
)

KEYWORD = {"type": "keyword"}
NOT_INDEXED = {"type": "object", "enabled": False}

NAME_FIELD = {
    "type": "text",
    "analyzer": "icu_analyzer",
    "fields": {
        "keyword": {"type": "keyword", "ignore_above": 1024},
        "translit": {"type": "text", "analyzer": "translit_analyzer"},
        "prefix": {"type": "text", "analyzer": "autocomplete_index", "search_analyzer": "autocomplete_search"},
    },
}
"""A person, organization, place or file name: ICU-folded, transliterated to Latin and prefix-searchable."""

TEXT_FIELD = {
    "type": "text",
    "analyzer": "icu_analyzer",
    "fields": {
        lang: {"type": "text", "analyzer": f"{lang}_analyzer"}
        for lang in ("english", "russian", "ukrainian", "chinese", "arabic", "persian", "french", "spanish")
    },
}
"""Free text in an unknown language: ICU everywhere, plus one stemmed sub-field per target language."""

DATA_DATE = {"type": "date"}
"""A date read from the data (birth, issue, sent, content, event): any year, millisecond precision."""
SYSTEM_DATE = {"type": "date_nanos"}
"""A time the system recorded (created, updated, reviewed): 1970 onward, the same precision Postgres sorts on."""

_DYNAMIC_TEMPLATES = [
    {
        "data_dates": {
            "match_pattern": "regex",
            "match": "^date_(of_.+|content.*|sent|received|start|end|taken|observed.*|first_seen|last_seen)$",
            "mapping": DATA_DATE,
        }
    },
    {"dates": {"match": "date_*", "mapping": SYSTEM_DATE}},
    {"strings": {"match_mapping_type": "string", "mapping": {"type": "keyword", "ignore_above": 2048}}},
]


BBQ = {"type": "bbq_hnsw"}
"""Better Binary Quantization: the HNSW graph over ~1-bit codes, float vectors kept for rescoring."""


def vector(dims: int, *, similarity: str = "cosine") -> dict:
    """A kNN vector field, indexed with BBQ."""
    return {"type": "dense_vector", "dims": dims, "index": True, "similarity": similarity, "index_options": BBQ}


def knn_query(
    *,
    embedding: list[float],
    filters: list[dict],
    min_similarity: float | None,
    wanted: int,
    field: str = "search.embedding",
    window: int = WINDOW,
    rescore_oversample: float = RESCORE_OVERSAMPLE,
) -> dict:
    """Nearest neighbours of `embedding` among documents matching `filters`, at least `min_similarity` apart.

    `wanted` is how far the caller pages (`page * limit`); at least `window` are ranked, and the total
    counts matches within them. Candidates come from the BBQ graph and are rescored on the float vectors.
    """
    k = max(wanted, window)
    knn = {
        "field": field,
        "query_vector": embedding,
        "k": k,
        "num_candidates": min(10_000, max(2 * k, 100)),
        "rescore_vector": {"oversample": rescore_oversample},
    }
    if filters:
        knn["filter"] = filters
    if min_similarity is not None:
        knn["similarity"] = min_similarity
    return {"knn": knn}


def inner_product(score: float) -> float:
    """A `max_inner_product` kNN score back to the 0-1 match strength Postgres returns.

    Elasticsearch scores an inner product `d` as `d + 1` when `d >= 0`, else `1 / (1 - d)`.
    """
    raw = score - 1 if score >= 1 else 1 - 1 / score
    return max(0.0, min(1.0, raw))


@dataclass(frozen=True)
class IndexSpec:
    """One read-model index: explicit mappings for searched fields; other strings are keywords, `date_*` dates."""

    name: str
    properties: dict
    analyzers: tuple[AnalyzerName, ...] = ()
    settings: dict = field(default_factory=dict)

    @property
    def alias(self) -> str:
        """The name repositories query."""
        return f"{PREFIX}{self.name}"

    def body(self) -> dict:
        """Settings and mappings for a new index."""
        analysis = build_analysis(*self.analyzers) if self.analyzers else {}
        return {
            "settings": {
                "number_of_shards": 1,
                "number_of_replicas": 0,
                **({"analysis": analysis} if analysis else {}),
                **self.settings,
            },
            "mappings": {
                "dynamic_templates": _DYNAMIC_TEMPLATES,
                "properties": {"search": {"type": "object"}, **self.properties},
            },
        }


async def _check_plugins(client: AsyncElasticsearch, spec: IndexSpec) -> None:
    needed = {_PLUGINS[a] for a in spec.analyzers if a in _PLUGINS}
    if not needed:
        return
    plugins = await client.cat.plugins(format="json")
    installed = {row["component"] for row in plugins.body} if isinstance(plugins, ListApiResponse) else set()
    missing = sorted(needed - installed)
    if missing:
        raise ConfigurationError(
            f"index {spec.alias} needs Elasticsearch plugins {missing}: "
            + "; ".join(f"bin/elasticsearch-plugin install {plugin}" for plugin in missing)
            + " on every node, then restart it"
        )


async def create_index(client: AsyncElasticsearch, spec: IndexSpec) -> str:
    """A new, empty, timestamped index for `spec` (not yet behind the alias)."""
    await _check_plugins(client, spec)
    name = f"{spec.alias}-{datetime.now(UTC):%Y%m%d%H%M%S%f}"
    await client.indices.create(index=name, body=spec.body())
    return name


async def ensure_index(client: AsyncElasticsearch, spec: IndexSpec) -> bool:
    """Create the index and alias if missing. Returns whether it was created."""
    if await client.indices.exists_alias(name=spec.alias):
        return False
    name = await create_index(client, spec)
    await client.indices.put_alias(index=name, name=spec.alias)
    return True


async def swap_alias(client: AsyncElasticsearch, spec: IndexSpec, index: str) -> None:
    """Point the alias at `index` and delete the indices it pointed at before."""
    try:
        old = list((await client.indices.get_alias(name=spec.alias)).body)
    except NotFoundError:
        old = []
    actions = [{"remove": {"index": name, "alias": spec.alias}} for name in old]
    await client.indices.update_aliases(actions=[*actions, {"add": {"index": index, "alias": spec.alias}}])
    for name in old:
        await client.indices.delete(index=name)


async def get_watermark(client: AsyncElasticsearch, index: str) -> datetime | None:
    """When the last sync into `index` started (rows changed after it are not yet projected)."""
    mapping = (await client.indices.get_mapping(index=index)).body
    meta = next(iter(mapping.values()))["mappings"].get("_meta", {})
    return datetime.fromisoformat(meta["synced_until"]) if meta.get("synced_until") else None


async def set_watermark(client: AsyncElasticsearch, index: str, value: datetime) -> None:
    """Record that every row changed before `value` is projected into `index`."""
    await client.indices.put_mapping(index=index, meta={"synced_until": value.isoformat()})


def document(model: BaseModel, **search: object) -> dict:
    """A document for `model`, with derived fields under `search`."""
    return {**model.model_dump(mode="json", by_alias=False), "search": search}


def utc_iso(value: str | None) -> str:
    """A date string from the data as UTC ISO 8601 (no offset means UTC, as Postgres reads it); "" when missing."""
    if not value:
        return ""
    parsed = datetime.fromisoformat(value)
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)).astimezone(UTC).isoformat()


def from_source[M: BaseModel](source: dict, model: type[M]) -> M:
    """The model a document was built from."""
    skip = {"search", *model.model_computed_fields}
    return model.model_validate({key: value for key, value in source.items() if key not in skip})


async def bulk_upsert(
    client: AsyncElasticsearch, index: str, docs: Iterable[tuple[str, dict]], *, refresh: bool | str = False
) -> int:
    """Index `(id, document)` pairs. Returns how many were written."""
    actions = ({"_op_type": "index", "_index": index, "_id": doc_id, "_source": doc} for doc_id, doc in docs)
    try:
        written, _ = await async_bulk(client, actions, refresh=refresh, raise_on_error=True, chunk_size=1000)
    except BulkIndexError as exc:
        first = next(iter(exc.errors[0].values()))
        raise BulkIndexError(
            f"{len(exc.errors)} document(s) failed to index into {index}; first ({first.get('_id')}): "
            f"{first.get('error')}",
            exc.errors,
        ) from exc
    return written


async def bulk_delete(
    client: AsyncElasticsearch, index: str, ids: Iterable[str], *, refresh: bool | str = False
) -> int:
    """Delete documents by id (missing ones are ignored). Returns how many were removed."""
    actions = ({"_op_type": "delete", "_index": index, "_id": doc_id} for doc_id in ids)
    deleted, _ = await async_bulk(client, actions, refresh=refresh, raise_on_error=False, chunk_size=1000)
    return deleted


async def all_ids(client: AsyncElasticsearch, index: str) -> set[str]:
    """Every document id in `index`."""
    ids: set[str] = set()
    response = await client.search(
        index=index, query={"match_all": {}}, source=False, size=10_000, scroll="2m", sort=["_doc"]
    )
    scroll_id = response["_scroll_id"]
    try:
        while hits := response["hits"]["hits"]:
            ids.update(hit["_id"] for hit in hits)
            response = await client.scroll(scroll_id=scroll_id, scroll="2m")
            scroll_id = response["_scroll_id"]
    finally:
        await client.clear_scroll(scroll_id=scroll_id)
    return ids


@dataclass(frozen=True)
class Page:
    """One page of hits and the exact total."""

    sources: list[dict]
    total: int
    ids: list[str]


async def search_page(
    client: AsyncElasticsearch,
    index: str,
    *,
    query: dict,
    sort: list | None = None,
    page: int = 1,
    limit: int = 25,
    source_excludes: list[str] | None = None,
) -> Page:
    """A page of documents matching `query` with an exact total."""
    response = await client.search(
        index=index,
        query=query,
        sort=sort,
        from_=(page - 1) * limit,
        size=limit,
        track_total_hits=True,
        source_excludes=["search"] if source_excludes is None else source_excludes,
    )
    hits = response["hits"]["hits"]
    return Page(
        sources=[hit["_source"] for hit in hits],
        total=response["hits"]["total"]["value"],
        ids=[hit["_id"] for hit in hits],
    )


async def get_source(
    client: AsyncElasticsearch, index: str, doc_id: str, *, excludes: list[str] | None = None
) -> dict | None:
    """One document's source, or None."""
    try:
        return (await client.get(index=index, id=doc_id, source_excludes=excludes or ["search"]))["_source"]
    except NotFoundError:
        return None


async def mget_sources(
    client: AsyncElasticsearch, index: str, ids: list[str], *, include_search: bool = False
) -> dict[str, dict]:
    """Sources of the documents that exist, by id (without `search` unless asked)."""
    if not ids:
        return {}
    excludes = [] if include_search else ["search"]
    response = await client.mget(index=index, ids=list(dict.fromkeys(ids)), source_excludes=excludes)
    return {doc["_id"]: doc["_source"] for doc in response["docs"] if doc.get("found")}


def bool_query(
    *,
    must: list | None = None,
    filters: list | None = None,
    should: list | None = None,
    must_not: list | None = None,
    minimum_should_match: int | None = None,
) -> dict:
    """A `bool` query from the non-empty clause lists (match_all when all are empty)."""
    clauses: dict[str, Any] = {
        k: v for k, v in {"must": must, "filter": filters, "should": should, "must_not": must_not}.items() if v
    }
    if not clauses:
        return {"match_all": {}}
    if should and minimum_should_match is not None:
        clauses["minimum_should_match"] = minimum_should_match
    return {"bool": clauses}


def terms(field_name: str, values: Iterable | None) -> list[dict]:
    """A one-clause filter list for `values`, or nothing when `values` is None."""
    return [] if values is None else [{"terms": {field_name: [v for v in values if v is not None]}}]


def term(field_name: str, value: object) -> list[dict]:
    """A one-clause filter list for `value`, or nothing when it is None."""
    return [] if value is None else [{"term": {field_name: value.value if hasattr(value, "value") else value}}]


async def distinct_count(client: AsyncElasticsearch, index: str, *, query: dict, field_name: str) -> int:
    """Exactly how many distinct values `field_name` takes over `query` (`cardinality` only estimates)."""
    count, after = 0, None
    while True:
        response = await client.search(
            index=index,
            query=query,
            size=0,
            aggs={
                "values": {
                    "composite": {
                        "sources": [{"value": {"terms": {"field": field_name}}}],
                        "size": 10_000,
                        **({"after": after} if after else {}),
                    }
                }
            },
        )
        page = response["aggregations"]["values"]
        count += len(page["buckets"])
        after = page.get("after_key")
        if not page["buckets"] or after is None:
            return count


async def scan_sources(
    client: AsyncElasticsearch, index: str, *, query: dict, includes: list[str]
) -> AsyncIterator[dict]:
    """Every document matching `query` (only `includes`), in no particular order."""
    async for hit in async_scan(client, index=index, query={"query": query}, _source_includes=includes, size=5000):
        yield hit["_source"]


async def distinct_values(client: AsyncElasticsearch, index: str, *, query: dict, field_name: str) -> list[str]:
    """Every distinct value of `field_name` over `query`, in byte order."""
    values, after = [], None
    while True:
        response = await client.search(
            index=index,
            query=query,
            size=0,
            aggs={
                "values": {
                    "composite": {
                        "sources": [{"value": {"terms": {"field": field_name}}}],
                        "size": 10_000,
                        **({"after": after} if after else {}),
                    }
                }
            },
        )
        page = response["aggregations"]["values"]
        values += [bucket["key"]["value"] for bucket in page["buckets"]]
        after = page.get("after_key")
        if not page["buckets"] or after is None:
            return values


def _trigrams(value: str) -> set[str]:
    trigrams: set[str] = set()
    for word in re.findall(r"[^\W_]+", value.lower()):
        padded = f"  {word} "
        trigrams.update(padded[i : i + 3] for i in range(len(padded) - 2))
    return trigrams


def trigram_similarity(a: str, b: str) -> float:
    """pg_trgm's `similarity(a, b)`: shared trigrams of the lowercased, padded words over all trigrams."""
    left, right = _trigrams(a), _trigrams(b)
    if not left or not right:
        return 0.0
    shared = len(left & right)
    return shared / (len(left) + len(right) - shared)
