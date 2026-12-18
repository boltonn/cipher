"""Dataset scope on Elasticsearch: a restricted request only ever reaches documents of datasets it may read.

`ScopedElasticsearch` is the client `get_client` builds. Every API call, namespaced ones included, goes
through its `perform_request`, so this is the one place scope is enforced. When the request is restricted
(`current_scope()` is not None, the same scope Postgres row-level security applies):

- searches, counts and kNN get a `terms` filter on the index's dataset field (`VISIBILITY`) over the
  readable datasets; `delete_by_query` / `update_by_query` over the writable ones;
- a by-id read (`get`, `get_source`, `exists`, `mget`) of a document outside the scope is not found, and a
  by-id `delete` / `update` outside the writable datasets is not found either;
- anything that can't be scoped (an unknown index or endpoint, a query string, suggesters, a `global`
  aggregation, point-in-time searches, retrievers) raises `UnscopedRequestError` instead of running.

Indices holding nothing from the data are in `NOT_CONTENT`, with why. Unrestricted requests (admins,
pipelines, startup) pass through untouched. `tests/test_elasticsearch_scope.py` fails when an index is in
neither table. See docs/access-control.md §2.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Any
from urllib.parse import unquote

from elastic_transport import ApiResponse, HeadApiResponse, ObjectApiResponse

from cipher.datastores.postgres.scope import current_scope
from cipher.schemas._base.exceptions import CipherError
from elasticsearch import AsyncElasticsearch, NotFoundError

VISIBILITY: dict[str, str] = {
    "cipher-chunks": "dataset_ids",
    "text_chunks": "dataset_ids",
    "cipher-texts": "search.dataset_id",
    "cipher-files": "dataset_id",
    "cipher-emails": "search.dataset_ids",
    "cipher-email-signatures": "dataset_id",
    "cipher-images": "search.dataset_ids",
    "cipher-faces": "search.dataset_ids",
    "cipher-mentions": "dataset_ids",
    "cipher-mention-relationships": "dataset_ids",
    "cipher-name-groups": "dataset_id",
    "cipher-entities": "search.dataset_ids",
    "cipher-persons": "search.dataset_ids",
    "cipher-relationships": "search.dataset_ids",
    "cipher-events": "search.dataset_ids",
    "cipher-locations": "search.dataset_ids",
    "cipher-entity-matches": "dataset_id",
    "cipher-relationship-candidates": "dataset_id",
    "cipher-table-mappings": "dataset_id",
    "cipher-dataset-profiles": "dataset_id",
    "cipher-comments": "search.dataset_ids",
}
"""Index (alias) -> the keyword field holding the datasets a document belongs to.

Documents whose Postgres row is visible through a parent carry the parent's datasets, written when
projected: a person its entity's, a location its own dataset plus those of the entities placed there,
a comment what it's on. A text document is one copy (its file's dataset), as is an email signature.
"""

NOT_CONTENT: dict[str, str] = {
    "cipher-datasets": "names and settings; discoverable ones are listed to everyone by design",
    "cipher-users": "accounts and memberships; routes return only the caller (admins: everyone)",
    "cipher-search-records": "a user's own search history, filtered by user_id in its repository",
    "cipher-tags": "labels (a tag name, a score) on items the reader reaches through scoped indices",
    "cipher-face-matches": "face-to-person scores, ids only; faces and persons are scoped",
}
"""Indices deliberately left unscoped, and why. Anything else a restricted request touches must be in `VISIBILITY`."""

_STAMP = re.compile(r"-\d{20}$")
_SEARCHES = frozenset({"search", "count"})
_BY_QUERY_WRITES = frozenset({"delete_by_query", "update_by_query"})
_BY_ID_READS = frozenset({"get", "get_source", "exists", "exists_source"})
_BY_ID_WRITES = frozenset({"delete", "update"})
_UNSCOPED = frozenset({"info", "ping", "scroll", "clear_scroll", "field_caps", "bulk", "index", "create"})
"""Endpoints returning no documents, plus continued scrolls (opened by a scoped search) and the writes
projecting Postgres rows the request's transaction was already allowed to change."""
_UNSCOPED_NAMESPACES = ("indices.", "cat.", "cluster.")
_UNSCOPABLE_BODY = frozenset({"pit", "suggest", "retriever", "sub_searches", "rank"})


class UnscopedRequestError(CipherError):
    """A restricted request asked Elasticsearch for something that can't be limited to its datasets."""


def index_rule(index: str) -> str | None:
    """The dataset field of `index` (an alias or a timestamped index behind one); None when it holds no content.

    Raises:
        UnscopedRequestError: The index is in neither `VISIBILITY` nor `NOT_CONTENT`.
    """
    name = _STAMP.sub("", index)
    if name in VISIBILITY:
        return VISIBILITY[name]
    if name in NOT_CONTENT:
        return None
    raise UnscopedRequestError(f"index {index!r} is in neither VISIBILITY nor NOT_CONTENT (elasticsearch/scope.py)")


def scope_filter(indices: Iterable[str], dataset_ids: Iterable[str]) -> dict | None:
    """The filter limiting `indices` to `dataset_ids`, or None when they hold no content.

    Raises:
        UnscopedRequestError: No index named, or indices with different dataset fields in one request.
    """
    rules = {index_rule(index) for index in indices}
    if not rules:
        raise UnscopedRequestError("a restricted request must name the index it searches")
    if len(rules) > 1:
        raise UnscopedRequestError(f"indices with different dataset fields in one request: {sorted(map(str, rules))}")
    field = rules.pop()
    return None if field is None else {"terms": {field: sorted(dataset_ids)}}


def _has_global(aggs: Mapping | None) -> bool:
    return any(
        "global" in agg or _has_global(agg.get("aggs") or agg.get("aggregations"))
        for agg in (aggs or {}).values()
        if isinstance(agg, Mapping)
    )


def _with_filter(knn: Mapping, scope: dict) -> dict:
    existing = knn.get("filter")
    filters = [existing] if isinstance(existing, Mapping) else list(existing or [])
    return {**knn, "filter": [*filters, scope]}


def scoped_search(body: Mapping | None, scope: dict | None) -> dict | None:
    """A search/count/by-query body whose query and kNN only match documents passing `scope`.

    Raises:
        UnscopedRequestError: The body uses something that searches past the query (see module docstring).
    """
    if scope is None:
        return dict(body) if body is not None else None
    scoped = dict(body or {})
    if refused := _UNSCOPABLE_BODY & scoped.keys():
        raise UnscopedRequestError(f"{sorted(refused)} can't be limited to the request's datasets")
    if _has_global(scoped.get("aggs") or scoped.get("aggregations")):
        raise UnscopedRequestError("a global aggregation reads past the request's datasets")
    if (knn := scoped.get("knn")) is not None:
        scoped["knn"] = _with_filter(knn, scope) if isinstance(knn, Mapping) else [_with_filter(k, scope) for k in knn]
    if "query" in scoped or knn is None:
        query = scoped.get("query")
        scoped["query"] = {"bool": {"filter": [scope], **({"must": [query]} if query else {})}}
    return scoped


def _indices(value: object) -> list[str]:
    """Index names from a path part (`a,b`, URL-quoted) or an msearch header (a name or a list)."""
    if isinstance(value, str):
        value = value.split(",")
    names = [str(name) for name in value] if isinstance(value, list) else []
    return [unquote(name) for name in names if name]


class ScopedElasticsearch(AsyncElasticsearch):
    """`AsyncElasticsearch` limiting every request to `current_scope()` (see the module docstring)."""

    async def perform_request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        body: Any | None = None,
        endpoint_id: str | None = None,
        path_parts: Mapping[str, Any] | None = None,
    ) -> ApiResponse[Any]:
        """Send the request, limited to the request's datasets when it is restricted."""
        scope = current_scope()
        send = {"params": params, "headers": headers, "endpoint_id": endpoint_id, "path_parts": path_parts}
        if scope is None or endpoint_id in _UNSCOPED or (endpoint_id or "").startswith(_UNSCOPED_NAMESPACES):
            return await super().perform_request(method, path, body=body, **send)
        indices = _indices((path_parts or {}).get("index"))
        if endpoint_id in _SEARCHES or endpoint_id in _BY_QUERY_WRITES:
            if params and "q" in params:
                raise UnscopedRequestError("a query-string (`q`) search can't be limited to the request's datasets")
            datasets = scope.writable if endpoint_id in _BY_QUERY_WRITES else scope.readable
            body = scoped_search(body, scope_filter(indices, datasets))
            return await super().perform_request(method, path, body=body, **send)
        if endpoint_id == "msearch":
            return await super().perform_request(method, path, body=self._scoped_msearch(body, indices), **send)
        if endpoint_id in _BY_ID_READS or endpoint_id in _BY_ID_WRITES:
            datasets = scope.writable if endpoint_id in _BY_ID_WRITES else scope.readable
            doc_id = unquote(str((path_parts or {}).get("id")))
            hidden = await self._hidden(indices=indices, ids=[doc_id], dataset_ids=datasets)
            if hidden is None:
                return await super().perform_request(method, path, body=body, **send)
            if endpoint_id in ("exists", "exists_source"):
                return HeadApiResponse(meta=replace(hidden.meta, status=404))
            raise NotFoundError(
                message=f"[{doc_id}] not found",
                meta=replace(hidden.meta, status=404),
                body={"_index": indices[0] if indices else None, "_id": doc_id, "found": False},
            )
        if endpoint_id == "mget":
            response = await super().perform_request(method, path, body=body, **send)
            return await self._scoped_mget(response, readable=scope.readable)
        raise UnscopedRequestError(f"Elasticsearch endpoint {endpoint_id!r} can't be limited to the request's datasets")

    def _scoped_msearch(self, body: object, indices: list[str]) -> list:
        scope = current_scope()
        if scope is None or not isinstance(body, list):
            raise UnscopedRequestError("msearch takes header/body pairs")
        scoped = []
        for header, search in zip(body[::2], body[1::2], strict=True):
            named = _indices(header.get("index")) or indices
            scoped += [header, scoped_search(search, scope_filter(named, scope.readable))]
        return scoped

    async def _hidden(
        self, *, indices: list[str], ids: list[str], dataset_ids: frozenset[str]
    ) -> ObjectApiResponse[Any] | None:
        """The (empty) lookup showing the documents are outside `dataset_ids`, or None when one is visible."""
        scope = scope_filter(indices, dataset_ids)
        if scope is None:
            return None
        response = await self.search(
            index=indices, query={"bool": {"filter": [{"ids": {"values": ids}}, scope]}}, size=0, track_total_hits=1
        )
        return response if response["hits"]["total"]["value"] == 0 else None

    async def _scoped_mget(self, response: ApiResponse[Any], *, readable: frozenset[str]) -> ApiResponse[Any]:
        docs = response.body["docs"]
        by_index: dict[str, list[str]] = {}
        for doc in docs:
            if doc.get("found"):
                by_index.setdefault(doc["_index"], []).append(doc["_id"])
        visible: set[tuple[str, str]] = set()
        for index, ids in by_index.items():
            scope = scope_filter([index], readable)
            if scope is None:
                visible.update((index, doc_id) for doc_id in ids)
                continue
            found = await self.search(
                index=index,
                query={"bool": {"filter": [{"ids": {"values": ids}}, scope]}},
                size=len(ids),
                source=False,
            )
            visible.update((index, hit["_id"]) for hit in found["hits"]["hits"])
        scoped = [
            doc
            if not doc.get("found") or (doc["_index"], doc["_id"]) in visible
            else {"_index": doc["_index"], "_id": doc["_id"], "found": False}
            for doc in docs
        ]
        return ObjectApiResponse(body={**response.body, "docs": scoped}, meta=response.meta)
