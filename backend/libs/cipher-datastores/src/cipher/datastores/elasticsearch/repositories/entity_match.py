"""Entity matches on Elasticsearch: the Verify / Resolve review queues.

Each document is the `EntityMatch` row plus, under `search`, the facts the queues show beside it:
the candidate entity's name, type, person bridge and whether it is canonical, how many merges are
pending against it, and the name-group key (`dataset_id|normalized_value`) the Resolve queue groups by.
"""

from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.entity_match import EntityMatchRepository
from cipher.datastores.elasticsearch.indices import ENTITIES, ENTITY_MATCHES, MENTIONS
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    mget_sources,
    search_page,
    term,
    terms,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.registry import planned
from cipher.schemas._base.common import SortOrder
from cipher.schemas._base.review import ReviewStatus
from cipher.schemas.graph.entity import MergeSuggestion
from cipher.schemas.graph.entity_match import (
    EntityMatch,
    EntityMatchBatchItem,
    EntityMatchCreate,
    EntityMatchGroup,
    EntityMatchReview,
    EntityMatchSearchParameters,
    MatchSortField,
    PaginatedEntityMatchesResponse,
    PaginatedEntityMatchGroupsResponse,
)
from cipher.schemas.graph.resolution_feature import ResolutionFeature
from cipher.schemas.ingestion.enrichment import MergeRuleCount
from elasticsearch import AsyncElasticsearch

_ROWS = """
SELECT m.*, e.display_name AS entity_name, e.entity_type AS target_type, e.person_id AS target_person_id,
       NOT e.is_provisional AS target_is_canonical
FROM entity_match m JOIN entity e ON e.id = m.entity_id
WHERE m.id = ANY(:ids)
"""
_PENDING_MERGES = """
SELECT provisional_entity_id, count(*) FROM entity_match
WHERE status = 'PENDING' AND provisional_entity_id = ANY(:ids) GROUP BY 1
"""


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = (await session.execute(text(_ROWS), {"ids": ids})).mappings().all()
    targets = list({row["entity_id"] for row in rows})
    pending = {key: value for key, value in await session.execute(text(_PENDING_MERGES), {"ids": targets})}
    docs = []
    for row in rows:
        match = EntityMatch.model_validate({k: v for k, v in row.items() if k not in ("entity_name",)})
        docs.append(
            (
                match.id,
                document(
                    match,
                    group_key=f"{match.dataset_id}|{match.normalized_value}" if match.normalized_value else None,
                    is_group=match.mention_id is None,
                    entity_name=row["entity_name"],
                    entity_type=str(row["target_type"]).lower() if row["target_type"] is not None else None,
                    entity_person_id=row["target_person_id"],
                    entity_is_canonical=bool(row["target_is_canonical"]),
                    entity_pending_merge_count=pending.get(match.entity_id, 0),
                ),
            )
        )
    return docs


ENTITY_MATCH_PROJECTION = Projection(
    spec=ENTITY_MATCHES,
    repository="entity_match",
    build=_build,
    all_ids_sql="SELECT id FROM entity_match",
    dataset_ids_sql="SELECT id FROM entity_match WHERE dataset_id = :dataset_id",
    changed_sql=(
        "SELECT id FROM entity_match WHERE date_updated > :since",
        "SELECT m.id FROM entity_match m JOIN entity e ON e.id = m.entity_id WHERE e.date_updated > :since",
        "SELECT target.id FROM entity_match changed JOIN entity_match target "
        "ON target.entity_id = changed.provisional_entity_id WHERE changed.date_updated > :since",
    ),
    tables=frozenset({"entity_match", "entity"}),
)


def _with_target(hit_source: dict, *, provisional_details: bool) -> EntityMatch:
    """The match with its candidate entity's read-time fields, as the Postgres queues return it."""
    search = hit_source["search"]
    update = {
        "entity_name": search["entity_name"],
        "entity_type": search["entity_type"],
        "entity_person_id": search["entity_person_id"],
    }
    if provisional_details:
        canonical = search["entity_is_canonical"]
        update |= {
            "entity_is_provisional": not canonical,
            "entity_pending_merge_count": None if canonical else search["entity_pending_merge_count"],
        }
    return from_source(hit_source, EntityMatch).model_copy(update=update)


async def _all(client: AsyncElasticsearch, query: dict, sort: list) -> list[dict]:
    response = await client.search(index=ENTITY_MATCHES.alias, query=query, sort=sort, size=10_000)
    return [hit["_source"] for hit in response["hits"]["hits"]]


async def merge_suggestions(client: AsyncElasticsearch, entity_ids: list[str]) -> dict[str, list[MergeSuggestion]]:
    """Pending merges for these provisional entities, best first (the entity list's duplicate hints)."""
    if not entity_ids:
        return {}
    sources = await _all(
        client,
        bool_query(
            filters=[*terms("provisional_entity_id", entity_ids), {"term": {"status": ReviewStatus.PENDING.value}}]
        ),
        [{"similarity_score": "desc"}, {"id": "asc"}],
    )
    out: dict[str, list[MergeSuggestion]] = {}
    for source in sources:
        features = sorted(
            (
                ResolutionFeature.model_validate(f)
                for f in (source.get("explanation") or {}).get("features", [])
                if f.get("level") not in ("none", "conflict") and ((f.get("contribution") or 0) > 0 or f.get("detail"))
            ),
            key=lambda f: -f.contribution,
        )
        out.setdefault(source["provisional_entity_id"], []).append(
            MergeSuggestion(
                match_id=source["id"],
                entity_id=source["entity_id"],
                entity_name=source["search"]["entity_name"],
                entity_type=source["search"]["entity_type"],
                entity_is_provisional=not source["search"]["entity_is_canonical"],
                similarity_score=source["similarity_score"],
                features=features[:3],
            )
        )
    return out


async def pending_group_keys(
    client: AsyncElasticsearch, *, dataset_ids: list[str] | None, entity_id: str | None
) -> list[str]:
    """Name groups with a pending resolution (to `entity_id`, when given)."""
    response = await client.search(
        index=ENTITY_MATCHES.alias,
        query=bool_query(
            filters=[
                {"term": {"search.is_group": True}},
                {"term": {"status": ReviewStatus.PENDING.value}},
                *terms("dataset_id", dataset_ids),
                *term("entity_id", entity_id),
            ]
        ),
        size=0,
        aggs={"keys": {"terms": {"field": "search.group_key", "size": 65_000}}},
    )
    return [bucket["key"] for bucket in response["aggregations"]["keys"]["buckets"]]


class ElasticsearchEntityMatchRepository(EntityMatchRepository):
    """Match reads over the `cipher-entity-matches` index."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = ENTITY_MATCHES.alias

    @override
    async def list_matches(self, request: EntityMatchSearchParameters) -> PaginatedEntityMatchesResponse:
        filters = [*term("entity_id", request.entity_id), *term("mention_id", request.mention_id)]
        filters += [*terms("dataset_id", request.dataset_ids), *term("status", request.status)]
        if request.min_similarity is not None:
            filters.append({"range": {"similarity_score": {"gte": request.min_similarity}}})
        column = "date_created" if request.sort_by == MatchSortField.DATE_CREATED else "similarity_score"
        page = await search_page(
            self.client,
            self.index,
            query=bool_query(filters=filters),
            sort=[{column: "desc" if request.sort_order == SortOrder.DESC else "asc"}, {"id": "asc"}],
            page=request.page,
            limit=request.limit,
        )
        return PaginatedEntityMatchesResponse(
            total=page.total,
            page=request.page,
            limit=request.limit,
            data=[from_source(s, EntityMatch) for s in page.sources],
        )

    @override
    async def list_for_provisional(self, *, provisional_entity_id: str) -> list[EntityMatch]:
        sources = await _all(
            self.client,
            bool_query(filters=[{"term": {"provisional_entity_id": provisional_entity_id}}]),
            [{"similarity_score": "desc"}, {"id": "asc"}],
        )
        return [_with_target(s, provisional_details=False) for s in sources]

    @override
    async def list_duplicates_of(self, *, entity_id: str) -> list[EntityMatch]:
        sources = await _all(
            self.client,
            bool_query(filters=[{"term": {"entity_id": entity_id}}, {"term": {"status": ReviewStatus.PENDING.value}}]),
            [{"similarity_score": "desc"}, {"id": "asc"}],
        )
        sources = [
            s
            for s in sources
            if not s.get("mention_id") and (s.get("provisional_entity_id") or s.get("normalized_value"))
        ]
        stubs = await mget_sources(
            self.client, ENTITIES.alias, [s["provisional_entity_id"] for s in sources if s.get("provisional_entity_id")]
        )
        return [
            from_source(s, EntityMatch).model_copy(
                update={"provisional_name": stubs.get(s.get("provisional_entity_id") or "", {}).get("display_name")}
            )
            for s in sources
        ]

    @override
    async def list_for_name_group(self, *, dataset_id: str, normalized_value: str) -> list[EntityMatch]:
        filters = [
            {"term": {"dataset_id": dataset_id}},
            {"term": {"normalized_value": normalized_value}},
            {"term": {"search.is_group": True}},
        ]
        sources = await _all(self.client, bool_query(filters=filters), [{"similarity_score": "desc"}, {"id": "asc"}])
        return [from_source(s, EntityMatch) for s in sources]

    async def _candidates(self, filters: list[dict], names: list[str]) -> dict[str, list[EntityMatch]]:
        sources = await _all(
            self.client,
            bool_query(filters=[*filters, *terms("normalized_value", names)]),
            [{"similarity_score": "desc"}, {"id": "asc"}],
        )
        by_name: dict[str, list[EntityMatch]] = {}
        for source in sources:
            by_name.setdefault(source["normalized_value"], []).append(_with_target(source, provisional_details=True))
        return by_name

    @override
    async def pending_resolutions(self, *, dataset_id: str, names: list[str]) -> dict[str, list[EntityMatch]]:
        if not names:
            return {}
        filters = [
            {"term": {"dataset_id": dataset_id}},
            {"term": {"search.is_group": True}},
            {"term": {"status": ReviewStatus.PENDING.value}},
        ]
        return await self._candidates(filters, names)

    @override
    async def list_match_groups(self, request: EntityMatchSearchParameters) -> PaginatedEntityMatchGroupsResponse:

        base = [
            {"term": {"search.is_group": True}},
            {"exists": {"field": "normalized_value"}},
            *terms("dataset_id", request.dataset_ids),
        ]
        base += term("status", request.status)
        if request.min_similarity is not None:
            base.append({"range": {"similarity_score": {"gte": request.min_similarity}}})
        unfiltered = list(base)
        if not request.include_provisional_entities:
            base.append({"term": {"search.entity_is_canonical": True}})

        async def group_keys(filters: list[dict]) -> list[str] | None:
            if not request.entity_id:
                return None
            response = await self.client.search(
                index=self.index,
                query=bool_query(filters=[*filters, {"term": {"entity_id": request.entity_id}}]),
                size=0,
                aggs={"keys": {"terms": {"field": "search.group_key", "size": 65_000}}},
            )
            return [b["key"] for b in response["aggregations"]["keys"]["buckets"]]

        async def count(filters: list[dict]) -> int:
            keys = await group_keys(filters)
            response = await self.client.search(
                index=self.index,
                query=bool_query(filters=[*filters, *terms("search.group_key", keys)]),
                size=0,
                aggs={"groups": {"cardinality": {"field": "search.group_key", "precision_threshold": 40000}}},
            )
            return response["aggregations"]["groups"]["value"]

        keys = await group_keys(base)
        order_by = "mention_count" if request.sort_by == MatchSortField.DATE_CREATED else "best"
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=[*base, *terms("search.group_key", keys)]),
            size=0,
            aggs={
                "total": {"cardinality": {"field": "search.group_key", "precision_threshold": 40000}},
                "groups": {
                    "terms": {
                        "field": "search.group_key",
                        "size": request.page * request.limit,
                        "order": [{order_by: "desc"}, {"_key": "asc"}],
                    },
                    "aggs": {
                        "best": {"max": {"field": "similarity_score"}},
                        "mention_count": {"max": {"field": "mention_count"}},
                        "status": {"terms": {"field": "status", "size": 1, "order": {"_key": "asc"}}},
                        "page": {"bucket_sort": {"from": (request.page - 1) * request.limit, "size": request.limit}},
                    },
                },
            },
        )
        aggs = response["aggregations"]
        total = aggs["total"]["value"]
        hidden = 0 if request.include_provisional_entities else await count(unfiltered) - total
        buckets = aggs["groups"]["buckets"]
        names = [b["key"].split("|", 1)[1] for b in buckets]
        by_name = await self._candidates(base, names) if names else {}
        surfaces = await self._surfaces(MENTIONS.alias, names)
        data = []
        for bucket in buckets:
            dataset_id, name = bucket["key"].split("|", 1)
            candidates = [c for c in by_name.get(name, []) if c.dataset_id == dataset_id]
            if not candidates:
                continue
            surface, files = surfaces.get(name, (name, 0))
            data.append(
                EntityMatchGroup(
                    dataset_id=dataset_id,
                    normalized_value=name,
                    surface=surface or name,
                    mention_count=candidates[0].mention_count or int(bucket["mention_count"]["value"] or 0),
                    file_count=files,
                    status=bucket["status"]["buckets"][0]["key"],
                    top=candidates[0],
                    alternatives=candidates[1:],
                )
            )
        return PaginatedEntityMatchGroupsResponse(
            total=total, page=request.page, limit=request.limit, data=data, hidden_provisional_total=hidden
        )

    async def _surfaces(self, mentions_index: str, names: list[str]) -> dict[str, tuple[str, int]]:
        """Most common written form and file count of each name, across its name mentions."""
        if not names:
            return {}
        response = await self.client.search(
            index=mentions_index,
            query=bool_query(filters=[{"term": {"entity_attribute": "name"}}, *terms("normalized_value", names)]),
            size=0,
            aggs={
                "names": {
                    "terms": {"field": "normalized_value", "size": len(names)},
                    "aggs": {
                        "surface": {"terms": {"field": "surface_text.keyword", "size": 1}},
                        "files": {"cardinality": {"field": "search.source", "precision_threshold": 40000}},
                    },
                }
            },
        )
        return {
            b["key"]: (b["surface"]["buckets"][0]["key"] if b["surface"]["buckets"] else b["key"], b["files"]["value"])
            for b in response["aggregations"]["names"]["buckets"]
        }

    @override
    @planned
    async def merge_rule_counts(self, *, dataset_id: str) -> list[MergeRuleCount]:
        raise NotImplementedError

    @override
    @planned
    async def unresolve_name_group(self, *, entity_id: str, normalized_value: str, reviewed_by: str) -> int:
        raise NotImplementedError

    @override
    @planned
    async def resolve_match(self, match_id: str, review: EntityMatchReview) -> EntityMatch | None:
        raise NotImplementedError

    @override
    @planned
    async def resolve_matches_batch(self, *, reviewed_by: str, decisions: list[EntityMatchBatchItem]) -> dict[str, int]:
        raise NotImplementedError

    @override
    @planned
    async def dismiss_name_group(
        self, *, dataset_id: str, normalized_value: str, reviewed_by: str, review_note: str | None = None
    ) -> int:
        raise NotImplementedError

    @override
    @planned
    async def create_merge_match(self, match: EntityMatchCreate) -> None:
        raise NotImplementedError
