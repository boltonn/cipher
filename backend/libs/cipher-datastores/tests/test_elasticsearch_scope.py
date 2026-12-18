"""Elasticsearch and Neo4j reads are limited to the request's datasets, as Postgres row-level security limits SQL.

No cluster needed: `perform_request` is replaced by a fake that records what the client would send.
"""

from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from elastic_transport import ApiResponseMeta, HttpHeaders, NodeConfig, ObjectApiResponse
from elasticsearch import AsyncElasticsearch, NotFoundError

from cipher.datastores.elasticsearch.mappings import build_text_chunk_mapping
from cipher.datastores.elasticsearch.projections import PROJECTIONS
from cipher.datastores.elasticsearch.repositories.text_chunk import DEFAULT_INDEX
from cipher.datastores.elasticsearch.scope import NOT_CONTENT, VISIBILITY, ScopedElasticsearch, UnscopedRequestError
from cipher.datastores.neo4j.graph import Neo4jGraphRepository
from cipher.datastores.postgres.scope import Scope, restrict_to
from cipher.schemas.graph.entity_relationship import TraversalDirection

SCOPE = Scope(readable=frozenset({"ds-a", "ds-open"}), writable=frozenset({"ds-a"}))
READABLE = {"terms": {"dataset_ids": ["ds-a", "ds-open"]}}
META = ApiResponseMeta(
    status=200, http_version="1.1", headers=HttpHeaders(), duration=0.0, node=NodeConfig("http", "localhost", 9200)
)


def _mappings() -> dict[str, dict]:
    indices = {projection.spec.alias: projection.spec.body()["mappings"] for projection in PROJECTIONS.values()}
    return {**indices, DEFAULT_INDEX: build_text_chunk_mapping()["mappings"]}


def test_every_index_is_scoped_or_explained():
    unclassified = _mappings().keys() - VISIBILITY.keys() - NOT_CONTENT.keys()
    assert not unclassified, (
        f"Add {sorted(unclassified)} to VISIBILITY (elasticsearch/scope.py) with the field holding its datasets, "
        "or to NOT_CONTENT with why it holds nothing from the data."
    )
    assert not VISIBILITY.keys() & NOT_CONTENT.keys()
    assert not (VISIBILITY.keys() | NOT_CONTENT.keys()) - _mappings().keys(), "entries for indices that don't exist"


@pytest.mark.parametrize("index", sorted(VISIBILITY))
def test_dataset_field_is_a_mapped_keyword(index: str):
    mapping = _mappings()[index]
    for part in VISIBILITY[index].split("."):
        mapping = mapping["properties"][part]
    assert mapping["type"] == "keyword"


def _ids_in(value: object) -> list[str]:
    if isinstance(value, dict):
        if "ids" in value and isinstance(value["ids"], dict):
            return value["ids"]["values"]
        return next((found for v in value.values() if (found := _ids_in(v))), [])
    if isinstance(value, list):
        return next((found for v in value if (found := _ids_in(v))), [])
    return []


class _Recorder:
    """Stands in for the cluster: records requests; `visible` ids are the ones a scoped id lookup finds."""

    def __init__(self, *, visible: set[str] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.visible = visible or set()

    async def __call__(self, method: str, path: str, **kwargs: Any) -> ObjectApiResponse:
        self.calls.append({"method": method, "path": path, **kwargs})
        endpoint, body = kwargs.get("endpoint_id"), kwargs.get("body") or {}
        if endpoint == "mget":
            ids = body.get("ids", [])
            docs = [{"_index": "cipher-mentions-20261218000000000000", "_id": i, "found": True} for i in ids]
            return ObjectApiResponse(body={"docs": docs}, meta=META)
        ids = _ids_in(body)
        hits = [{"_id": i} for i in ids if i in self.visible]
        return ObjectApiResponse(
            body={"hits": {"total": {"value": len(hits)}, "hits": hits}, "count": 0, "_source": {}}, meta=META
        )

    def body(self, at: int = -1) -> dict:
        return self.calls[at]["body"]


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> _Recorder:
    fake = _Recorder(visible={"seen"})

    async def perform_request(_client: AsyncElasticsearch, method: str, path: str, **kwargs: Any) -> ObjectApiResponse:
        return await fake(method, path, **kwargs)

    monkeypatch.setattr(AsyncElasticsearch, "perform_request", perform_request)
    return fake


@pytest.fixture
def scoped() -> Iterator[None]:
    restrict_to(SCOPE)
    yield
    restrict_to(None)


@pytest.fixture
def client() -> ScopedElasticsearch:
    return ScopedElasticsearch(hosts="http://localhost:9200")


async def test_unrestricted_request_is_untouched(recorder: _Recorder, client: ScopedElasticsearch):
    await client.search(index="cipher-mentions", query={"term": {"entity_id": "e1"}})
    assert recorder.body() == {"query": {"term": {"entity_id": "e1"}}}


async def test_search_is_filtered_to_readable_datasets(recorder: _Recorder, client: ScopedElasticsearch, scoped: None):
    await client.search(index="cipher-mentions", query={"term": {"entity_id": "e1"}}, aggs={"n": {"terms": {}}})
    assert recorder.body()["query"] == {"bool": {"filter": [READABLE], "must": [{"term": {"entity_id": "e1"}}]}}


async def test_each_index_uses_its_dataset_field(recorder: _Recorder, client: ScopedElasticsearch, scoped: None):
    await client.count(index="cipher-texts")
    assert recorder.body() == {"query": {"bool": {"filter": [{"terms": {"search.dataset_id": ["ds-a", "ds-open"]}}]}}}


async def test_knn_only_search_filters_the_knn(recorder: _Recorder, client: ScopedElasticsearch, scoped: None):
    knn = {"field": "embedding", "query_vector": [0.1], "k": 5, "num_candidates": 50, "filter": {"term": {"x": 1}}}
    await client.search(index="cipher-chunks", knn=knn)
    sent = recorder.body()
    assert "query" not in sent
    assert sent["knn"]["filter"] == [{"term": {"x": 1}}, READABLE]


async def test_index_without_content_is_not_filtered(recorder: _Recorder, client: ScopedElasticsearch, scoped: None):
    await client.search(index="cipher-datasets-20261218000000000000", query={"match_all": {}})
    assert recorder.body() == {"query": {"match_all": {}}}


async def test_by_query_writes_use_writable_datasets(recorder: _Recorder, client: ScopedElasticsearch, scoped: None):
    await client.delete_by_query(index="cipher-chunks", query={"term": {"text_id": "t"}})
    assert recorder.body()["query"]["bool"]["filter"] == [{"terms": {"dataset_ids": ["ds-a"]}}]


async def test_get_outside_scope_is_not_found(recorder: _Recorder, client: ScopedElasticsearch, scoped: None):
    await client.get(index="cipher-faces", id="seen")
    assert recorder.calls[-1]["endpoint_id"] == "get"
    with pytest.raises(NotFoundError):
        await client.get(index="cipher-faces", id="hidden")
    assert recorder.calls[-1]["endpoint_id"] == "search"


async def test_mget_hides_documents_outside_scope(recorder: _Recorder, client: ScopedElasticsearch, scoped: None):
    response = await client.mget(index="cipher-mentions", ids=["seen", "hidden"])
    assert [(d["_id"], d["found"]) for d in response["docs"]] == [("seen", True), ("hidden", False)]


async def test_msearch_scopes_every_search(recorder: _Recorder, client: ScopedElasticsearch, scoped: None):
    await client.msearch(searches=[{"index": "cipher-mentions"}, {"query": {"match_all": {}}}])
    assert recorder.body()[1]["query"]["bool"]["filter"] == [READABLE]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"index": "cipher-unknown", "query": {"match_all": {}}},
        {"query": {"match_all": {}}},
        {"index": "cipher-mentions", "q": "name:x"},
        {"index": "cipher-mentions", "aggs": {"all": {"global": {}, "aggs": {"t": {"top_hits": {}}}}}},
        {"index": "cipher-mentions", "suggest": {"s": {"text": "x", "term": {"field": "surface_text"}}}},
        {"index": "cipher-mentions,cipher-texts", "query": {"match_all": {}}},
    ],
)
async def test_unscopable_requests_are_refused(
    recorder: _Recorder, client: ScopedElasticsearch, scoped: None, kwargs: dict
):
    with pytest.raises(UnscopedRequestError):
        await client.search(**kwargs)
    assert not recorder.calls


async def test_unlisted_endpoints_are_refused(recorder: _Recorder, client: ScopedElasticsearch, scoped: None):
    with pytest.raises(UnscopedRequestError):
        await client.terms_enum(index="cipher-mentions", field="surface_text.keyword")


async def test_neo4j_edges_are_walked_in_scope(scoped: None):
    driver = MagicMock()
    driver.execute_query = AsyncMock(return_value=([], None, None))
    repository = Neo4jGraphRepository(MagicMock(), driver=driver)
    await repository._stored_edges(
        frontier={"e1"},
        relationship_types=None,
        direction=TraversalDirection.BOTH,
        limit=10,
        excluded=frozenset(),
        min_weight=0.0,
    )
    query, params = driver.execute_query.call_args.args[0], driver.execute_query.call_args.kwargs
    assert params["scope"] == ["ds-a", "ds-open"]
    assert "$scope IS NULL OR" in query
