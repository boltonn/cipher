"""Entities on Elasticsearch: names searchable across scripts, evidence counts per dataset and source tag.

Each document is the `Entity` the Postgres repository returns, plus `search`: the name in ICU,
transliterated and prefix forms, the datasets it belongs to (scoped, or mentioned in for
dataset-agnostic nodes), and nested `evidence` rows -- one per (dataset, file source tags) with
mention / file counts -- so dataset and source-tag filters sum exactly.
"""

from typing import Any, override

from pydantic_core import to_jsonable_python
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.entity import EntityRepository, Removed
from cipher.datastores.elasticsearch.indices import ENTITIES, FACES, MENTIONS, RELATIONSHIPS
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    distinct_count,
    document,
    from_source,
    get_source,
    mget_sources,
    scan_sources,
    search_page,
    term,
    terms,
)
from cipher.datastores.elasticsearch.repositories import organization
from cipher.datastores.elasticsearch.repositories.entity_match import merge_suggestions
from cipher.datastores.elasticsearch.repositories.mention import COPIES_SQL, COPY_FACTS_SQL
from cipher.datastores.elasticsearch.repositories.organization import sub_org_links
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.postgres.repositories.entity import PostgresEntityRepository
from cipher.datastores.postgres.utils import normalize_name
from cipher.datastores.registry import planned
from cipher.schemas._base.base import StrEnum, camelize_value
from cipher.schemas._base.common import SortOrder
from cipher.schemas.graph.entity import (
    BreakdownItem,
    Entity,
    EntityAttributeValues,
    EntityBreakdown,
    EntityCreate,
    EntityListItem,
    EntityProfile,
    EntitySearchParameters,
    EntitySearchResult,
    EntitySortField,
    EntitySummary,
    EntityUpdate,
    MergeSuggestion,
    PaginatedEntitiesResponse,
    PaginatedLinkedSelectorsResponse,
    PaginatedRelatedEntitiesResponse,
    RelatedEntity,
    RelatedEntitySearchParameters,
    RelatedEntitySort,
    RestrictedEvidence,
    SelectorMention,
    SelectorSource,
)
from cipher.schemas.graph.entity_match import NameElsewhere
from cipher.schemas.graph.location import LocationCreate, LocationUpdate
from cipher.schemas.graph.mention import Mention, MentionedType, MentionProvenance
from cipher.schemas.graph.ontology import (
    LOW_SIGNAL_RELATIONSHIPS,
    EntityType,
    RelationshipType,
    SelectorSubtype,
    SelectorType,
)
from cipher.schemas.graph.organization import (
    MovePeopleResult,
    OrganizationCreate,
    OrganizationPeopleParameters,
    OrganizationStructure,
    OrganizationSuggestion,
    OrganizationTree,
    OrganizationUpdate,
    PaginatedOrganizationPeople,
)
from cipher.schemas.graph.selector import OwnedSelector, SelectorCreate, SelectorUpdate
from cipher.schemas.graph.vehicle import VehicleUpdate
from cipher.schemas.interaction.tag import TagSource
from elasticsearch import AsyncElasticsearch

_ROWS = """
SELECT e.*, NOT e.is_provisional AS is_canonical,
       s.selector_type, s.selector_subtype, s.normalized_value AS selector_value,
       lower(coalesce(o.country, l.country)) AS country,
       p.date_of_birth
FROM entity e
LEFT JOIN selector s ON s.entity_id = e.id
LEFT JOIN organization o ON o.entity_id = e.id
LEFT JOIN location l ON l.id = e.location_id
LEFT JOIN person p ON p.id = e.person_id
WHERE e.id = ANY(:ids)
"""
# Per dataset the mention is in, and the source tags every copy holding it carries (`mention.py` `COPY_FACTS_SQL`);
# files count sources: a text once however many copies hold it.
_EVIDENCE = f"""
SELECT m.entity_id, ds.dataset_id, tags.source_tags,
       count(*) AS mention_count, count(DISTINCT coalesce(m.file_id, m.mentioned_id)) AS file_count,
       coalesce(bool_or(m.field_path LIKE 'header.%'), false) AS is_correspondent,
       coalesce(array_agg(DISTINCT m.extractor) FILTER (WHERE m.extractor IS NOT NULL), '{{}}') AS extractors
FROM mention m CROSS JOIN LATERAL unnest(m.dataset_ids) AS ds(dataset_id)
{COPY_FACTS_SQL}
WHERE m.entity_id = ANY(:ids)
GROUP BY 1, 2, 3
"""
_RELATIONSHIPS = """
SELECT entity_id, count(*) FROM (
    SELECT src_entity_id AS entity_id FROM entity_relationship WHERE src_entity_id = ANY(:ids)
    UNION ALL SELECT dst_entity_id FROM entity_relationship WHERE dst_entity_id = ANY(:ids)
) edges GROUP BY 1
"""
_PENDING = """
SELECT coalesce(provisional_entity_id, entity_id), count(*) FROM entity_match
WHERE status = 'PENDING' AND (entity_id = ANY(:ids) OR provisional_entity_id = ANY(:ids))
GROUP BY 1
"""


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = (await session.execute(text(_ROWS), {"ids": ids})).mappings().all()
    evidence: dict[str, list[dict]] = {}
    for row in (await session.execute(text(_EVIDENCE), {"ids": ids})).mappings():
        evidence.setdefault(row["entity_id"], []).append(
            {
                k: row[k]
                for k in ("dataset_id", "source_tags", "mention_count", "file_count", "is_correspondent", "extractors")
            }
        )
    relationships = dict((await session.execute(text(_RELATIONSHIPS), {"ids": ids})).tuples().all())
    pending = dict((await session.execute(text(_PENDING), {"ids": ids})).tuples().all())
    entities = {row["id"]: Entity.model_validate(dict(row)) for row in rows}
    details = await PostgresEntityRepository(session=session).detail_dicts(list(entities.values()))
    docs = []
    for row in rows:
        entity = entities[row["id"]]
        rows_for = evidence.get(entity.id, [])
        dataset_ids = sorted(entity.dataset_ids)
        docs.append(
            (
                entity.id,
                document(
                    entity,
                    name_key=entity.display_name_normalized,
                    dataset_ids=dataset_ids,
                    is_canonical=bool(row["is_canonical"]),
                    selector_value=row["selector_value"],
                    country=row["country"],
                    date_of_birth=row["date_of_birth"].isoformat() if row["date_of_birth"] else None,
                    relationship_count=relationships.get(entity.id, 0),
                    pending_match_count=pending.get(entity.id, 0),
                    evidence=rows_for,
                    detail=_wire_detail(details.get(entity.id)),
                ),
            )
        )
    return docs


ENTITY_PROJECTION = Projection(
    spec=ENTITIES,
    repository="entity",
    build=_build,
    all_ids_sql="SELECT id FROM entity",
    dataset_ids_sql="SELECT id FROM entity WHERE dataset_ids @> ARRAY[CAST(:dataset_id AS text)]",
    changed_sql=(
        "SELECT id FROM entity WHERE date_updated > :since",
        "SELECT entity_id FROM selector WHERE date_updated > :since",
        "SELECT entity_id FROM organization WHERE date_updated > :since",
        "SELECT e.id FROM entity e JOIN location l ON l.id = e.location_id WHERE l.date_updated > :since",
        "SELECT e.id FROM entity e JOIN person p ON p.id = e.person_id WHERE p.date_updated > :since",
        "SELECT DISTINCT entity_id FROM mention WHERE date_updated > :since",
        f"SELECT DISTINCT m.entity_id FROM file f JOIN mention m ON {COPIES_SQL} WHERE f.date_updated > :since",
        "SELECT src_entity_id FROM entity_relationship WHERE date_updated > :since "
        "UNION SELECT dst_entity_id FROM entity_relationship WHERE date_updated > :since",
        "SELECT coalesce(provisional_entity_id, entity_id) FROM entity_match WHERE date_updated > :since "
        "UNION SELECT entity_id FROM entity_match WHERE date_updated > :since",
    ),
    tables=frozenset(
        {
            "entity",
            "selector",
            "organization",
            "location",
            "person",
            "mention",
            "file",
            "entity_relationship",
            "entity_match",
        }
    ),
)


def _evidence_filter(dataset_ids: list[str] | None, exclude_source_tags: list[str] | None) -> dict:
    return bool_query(
        filters=terms("search.evidence.dataset_id", dataset_ids),
        must_not=terms("search.evidence.source_tags", exclude_source_tags),
    )


def _evidence_counts(rows: list[dict], dataset_ids: list[str] | None, exclude: list[str] | None) -> dict:
    kept = [
        r
        for r in rows
        if (dataset_ids is None or r["dataset_id"] in dataset_ids)
        and not (exclude and set(r["source_tags"]) & set(exclude))
    ]
    return {
        "mention_count": sum(r["mention_count"] for r in kept),
        "file_count": sum(r["file_count"] for r in kept),
        "is_correspondent": any(r["is_correspondent"] for r in kept),
    }


def _name_query(query: str) -> dict:
    """Names matching `query`: exact key, prefix, words in any script (folded or transliterated), or a typo away."""
    key = normalize_name(query)
    return bool_query(
        should=[
            {"term": {"search.name_key": {"value": key, "boost": 8}}},
            {"prefix": {"search.name_key": {"value": key, "boost": 4}}},
            {"wildcard": {"search.name_key": {"value": f"*{key}*", "boost": 2}}},
            {
                "multi_match": {
                    "query": query,
                    "fields": ["display_name^2", "display_name.translit^2", "aliases", "aliases.translit"],
                    "minimum_should_match": "1<-1",
                }
            },
            {"match_phrase": {"display_name.translit": {"query": query, "boost": 3}}},
            {"match": {"display_name.prefix": {"query": query, "operator": "and"}}},
            {"match": {"display_name.translit": {"query": query, "fuzziness": "AUTO", "operator": "and"}}},
        ],
        minimum_should_match=1,
    )


def _wire_detail(detail: dict | None) -> dict | None:
    """A detail row JSON-ready, enum values in their wire form (`EntityProfile` camelizes only enum objects)."""
    if detail is None:
        return None
    return to_jsonable_python({k: camelize_value(v.value) if isinstance(v, StrEnum) else v for k, v in detail.items()})


_SENT = ("header.from", "header.sender")
_RECEIVED = ("header.to", "header.cc", "header.bcc")


def _selector_source(bucket: dict) -> SelectorSource:
    """One extractor's terms bucket as a `SelectorSource` (the file, through its earliest copy, when only one)."""
    file_count = int(bucket["files"]["value"])
    file_id = focus_offset = None
    if file_count == 1:
        copies, sources = bucket["copy"]["buckets"], bucket["source"]["buckets"]
        file_id = copies[0]["key"] if copies else (sources[0]["key"] if sources else None)
        focus = bucket["in_text"]["focus"]["value"]
        focus_offset = int(focus) if focus is not None else None
    return SelectorSource(source=bucket["key"], file_count=file_count, file_id=file_id, focus_offset=focus_offset)


class ElasticsearchEntityRepository(EntityRepository):
    """Entity reads over the `cipher-entities` index."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = ENTITIES.alias

    @override
    async def get_entity(self, entity_id: str) -> Entity | None:
        source = await get_source(self.client, self.index, entity_id)
        return from_source(source, Entity) if source else None

    @override
    async def list_entities(self, request: EntitySearchParameters) -> PaginatedEntitiesResponse:
        filters = [*terms("search.dataset_ids", request.dataset_ids), *term("entity_type", request.entity_type)]
        filters += [*term("is_verified", request.is_verified), *terms("tags", request.tags)]
        filters += [*term("selector_type", request.selector_type), *term("selector_subtype", request.selector_subtype)]
        filters += [*term("search.country", request.country and request.country.lower())]
        if request.provisional is not None:
            filters.append({"term": {"search.is_canonical": not request.provisional}})
        must_not = [{"term": {"entity_type": EntityType.SELECTOR.value}}] if request.provisional else []
        must_not += terms("tags", request.negative_tags)
        if request.date_of_birth_from or request.date_of_birth_to:
            bounds = {"gte": request.date_of_birth_from, "lte": request.date_of_birth_to}
            filters.append({"range": {"search.date_of_birth": {k: v.isoformat() for k, v in bounds.items() if v}}})
        if request.exclude_source_tags:
            filters.append(
                {
                    "nested": {
                        "path": "search.evidence",
                        "query": _evidence_filter(request.dataset_ids, request.exclude_source_tags),
                    }
                }
            )
        if request.min_mentions and request.min_mentions > 1:
            # evidence rows are per dataset and source tags: an entity qualifies on one row reaching it
            evidence = bool_query(
                filters=[
                    *terms("search.evidence.dataset_id", request.dataset_ids),
                    {"range": {"search.evidence.mention_count": {"gte": request.min_mentions}}},
                ],
                must_not=terms("search.evidence.source_tags", request.exclude_source_tags),
            )
            filters.append({"nested": {"path": "search.evidence", "query": evidence}})
        if request.sources:
            found_by = bool_query(
                filters=[
                    *terms("search.evidence.dataset_id", request.dataset_ids),
                    *terms("search.evidence.extractors", request.sources),
                ]
            )
            filters.append({"nested": {"path": "search.evidence", "query": found_by}})
        links: list[tuple[str, str]] = []
        if request.is_top_level is not None or request.entity_type == EntityType.ORGANIZATION:
            links = await sub_org_links(self.client, dataset_ids=request.dataset_ids)
        if request.is_top_level is not None:
            units = {"ids": {"values": sorted({child for child, _ in links})}}
            (must_not if request.is_top_level else filters).append(units)
        must = [_name_query(request.query)] if request.query else []
        direction = "desc" if request.sort_order == SortOrder.DESC else "asc"
        nested = {
            "path": "search.evidence",
            "filter": _evidence_filter(request.dataset_ids, request.exclude_source_tags),
        }
        sort_by = request.sort_by
        sort: list[dict[str, Any] | str]
        if sort_by == EntitySortField.RELEVANCE and request.query:
            sort = [{"search.is_canonical": "desc"}, "_score", {"search.name_key": "asc"}]
        elif sort_by in (EntitySortField.MENTION_COUNT, EntitySortField.FILE_COUNT, EntitySortField.EVIDENCE):
            sort = [
                {
                    "search.evidence.is_correspondent": {
                        "order": direction,
                        "mode": "max",
                        "nested": nested,
                        "missing": "_last",
                    }
                },
                {
                    "search.evidence.file_count": {
                        "order": direction,
                        "mode": "sum",
                        "nested": nested,
                        "missing": "_last",
                    }
                },
                {
                    "search.evidence.mention_count": {
                        "order": direction,
                        "mode": "sum",
                        "nested": nested,
                        "missing": "_last",
                    }
                },
            ]
            if sort_by == EntitySortField.MENTION_COUNT:
                sort = [sort[2]]
            elif sort_by == EntitySortField.FILE_COUNT:
                sort = sort[1:]
            sort.append({"search.name_key": "asc"})
        else:
            column = {
                EntitySortField.DATE_CREATED: "date_created",
                EntitySortField.DATE_UPDATED: "date_updated",
            }.get(sort_by, "search.name_key")
            sort = [{column: direction}, {"search.name_key": "asc"}, {"id": "asc"}]
        response = await self.client.search(
            index=self.index,
            query=bool_query(must=must, filters=filters, must_not=must_not),
            sort=sort,
            from_=(request.page - 1) * request.limit,
            size=request.limit,
            track_total_hits=True,
        )
        hits = response["hits"]["hits"]
        suggestions = await self._merge_suggestions([h["_id"] for h in hits]) if request.provisional else {}
        sub_units: dict[str, set[str]] = {}
        for child, parent in links:
            sub_units.setdefault(parent, set()).add(child)
        data = []
        for hit in hits:
            search = hit["_source"]["search"]
            data.append(
                EntityListItem(
                    **from_source(hit["_source"], Entity).model_dump(),
                    **_evidence_counts(search["evidence"], request.dataset_ids, request.exclude_source_tags),
                    relationship_count=search["relationship_count"],
                    pending_match_count=search["pending_match_count"],
                    sub_unit_count=len(sub_units.get(hit["_id"], ())),
                    merge_suggestions=suggestions.get(hit["_id"], []),
                )
            )
        return PaginatedEntitiesResponse(
            total=response["hits"]["total"]["value"], page=request.page, limit=request.limit, data=data
        )

    async def _merge_suggestions(self, entity_ids: list[str]) -> dict[str, list[MergeSuggestion]]:

        return await merge_suggestions(self.client, entity_ids)

    @override
    async def entity_breakdown(self, *, dataset_ids: list[str] | None = None) -> EntityBreakdown:
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=terms("search.dataset_ids", dataset_ids)),
            size=0,
            track_total_hits=True,
            aggs={
                "by_type": {"terms": {"field": "entity_type", "size": 100}},
                "selectors": {
                    "filter": {"exists": {"field": "search.selector_value"}},
                    "aggs": {
                        "by_type": {"terms": {"field": "selector_type", "size": 100}},
                        "by_subtype": {"terms": {"field": "selector_subtype", "size": 200}},
                    },
                },
            },
        )
        aggs = response["aggregations"]

        def items(buckets: list[dict]) -> list[BreakdownItem]:
            return [BreakdownItem(key=b["key"], count=b["doc_count"]) for b in buckets]

        return EntityBreakdown(
            total=response["hits"]["total"]["value"],
            by_entity_type=items(aggs["by_type"]["buckets"]),
            by_selector_type=items(aggs["selectors"]["by_type"]["buckets"]),
            by_selector_subtype=items(aggs["selectors"]["by_subtype"]["buckets"]),
        )

    @override
    async def search_by_name(
        self,
        *,
        dataset_id: str | None,
        query: str,
        limit: int = 10,
        entity_type: EntityType | None = None,
        exclude_selectors: bool = False,
    ) -> list[EntitySearchResult]:
        filters = [*term("search.dataset_ids", dataset_id), *term("entity_type", entity_type)]
        must_not = term("entity_type", EntityType.SELECTOR) if exclude_selectors else None
        response = await self.client.search(
            index=self.index,
            query=bool_query(must=[_name_query(query)], filters=filters, must_not=must_not),
            sort=[{"search.is_canonical": "desc"}, "_score", {"search.name_key": "asc"}],
            size=limit,
            track_scores=True,
        )
        hits = response["hits"]["hits"]
        top = max((hit["_score"] or 0 for hit in hits), default=1) or 1
        results = []
        for hit in hits:
            entity = from_source(hit["_source"], Entity)
            results.append(
                EntitySearchResult(
                    id=entity.id,
                    entity_type=entity.entity_type,
                    display_name=entity.display_name or "",
                    is_verified=entity.is_verified,
                    is_provisional=entity.is_provisional,
                    match_reason="name search",
                    score=round(min(1.0, (hit["_score"] or 0) / top), 3),
                )
            )
        return results

    @override
    async def search_by_selector(
        self, *, dataset_id: str | None, normalized_value: str, selector_type: SelectorType | None = None
    ) -> Entity | None:
        filters = [
            {"term": {"search.selector_value": normalized_value}},
            *term("selector_type", selector_type),
            *term("search.dataset_ids", dataset_id),
        ]
        response = await self.client.search(index=self.index, query=bool_query(filters=filters), size=1)
        hits = response["hits"]["hits"]
        return from_source(hits[0]["_source"], Entity) if hits else None

    @override
    async def owned_selectors(self, entity_ids: list[str]) -> list[OwnedSelector]:

        if not entity_ids:
            return []
        page = await search_page(
            self.client,
            RELATIONSHIPS.alias,
            query=bool_query(
                filters=[*terms("src_entity_id", entity_ids), {"term": {"relationship_type": "has_selector"}}]
            ),
            limit=10_000,
        )
        selectors = await mget_sources(
            self.client, self.index, [s["dst_entity_id"] for s in page.sources], include_search=True
        )
        owned = [
            OwnedSelector(
                owner_id=s["src_entity_id"],
                selector_id=s["dst_entity_id"],
                display_name=selector["display_name"],
                selector_type=selector["selector_type"],
                normalized_value=selector["search"]["selector_value"],
            )
            for s in page.sources
            if (selector := selectors.get(s["dst_entity_id"])) and selector.get("selector_type")
        ]
        return sorted(owned, key=lambda selector: selector.display_name)

    @override
    async def get_profile(self, entity_id: str) -> EntityProfile | None:

        source = await get_source(self.client, self.index, entity_id, excludes=["search.evidence"])
        if source is None:
            return None
        entity = from_source(source, Entity)
        mentions = {"term": {"entity_id": entity_id}}
        counts = await self.client.search(
            index=MENTIONS.alias,
            query=mentions,
            size=5,
            sort=[{"date_created": "desc"}, {"id": "asc"}],
            source_excludes=["search"],
            aggs={"provenance": {"terms": {"field": "provenance", "size": 20}}},
        )
        text_files = await distinct_count(
            self.client,
            MENTIONS.alias,
            query=bool_query(
                filters=[
                    mentions,
                    {"term": {"provenance": MentionProvenance.TEXT.value}},
                ]
            ),
            field_name="search.source",
        )
        related = await self.list_related(
            entity_id, RelatedEntitySearchParameters(sort=RelatedEntitySort.WEIGHT, limit=8, page=1)
        )
        selectors = await self.list_related(
            entity_id,
            RelatedEntitySearchParameters(
                entity_type=EntityType.SELECTOR, sort=RelatedEntitySort.NAME, limit=12, page=1
            ),
        )
        face_ids: list[str] = []
        if entity.person_id:
            faces = await search_page(
                self.client,
                FACES.alias,
                query={"term": {"person_id": entity.person_id}},
                sort=[{"id": "asc"}],
                limit=10_000,
            )
            face_ids = faces.ids
        return EntityProfile(
            entity=entity,
            detail=source["search"].get("detail"),
            selectors=[n.entity for n in selectors.data],
            selector_mentions=await self._selector_mentions([n.entity.id for n in selectors.data]),
            mention_counts={b["key"]: b["doc_count"] for b in counts["aggregations"]["provenance"]["buckets"]},
            file_count=text_files,
            related_entities=related.data,
            related_total=related.total,
            selector_total=selectors.total,
            top_mentions=[from_source(hit["_source"], Mention) for hit in counts["hits"]["hits"]],
            face_ids=face_ids,
        )

    async def list_selectors(self, entity_id: str, *, page: int, limit: int) -> PaginatedLinkedSelectorsResponse:
        """One page of the selectors linked to an entity, by name, with each one's usage counts."""
        found = await self.list_related(
            entity_id,
            RelatedEntitySearchParameters(
                entity_type=EntityType.SELECTOR, sort=RelatedEntitySort.NAME, limit=limit, page=page
            ),
        )
        return PaginatedLinkedSelectorsResponse(
            total=found.total,
            page=page,
            limit=limit,
            data=[n.entity for n in found.data],
            selector_mentions=await self._selector_mentions([n.entity.id for n in found.data]),
        )

    async def _selector_mentions(self, selector_ids: list[str]) -> list[SelectorMention]:
        """Mentions sharing each selector's normalized value: total, sent / received emails, sources by extractor."""
        sources = await mget_sources(self.client, self.index, selector_ids, include_search=True)
        out = []
        for selector_id in dict.fromkeys(selector_ids):
            source = sources.get(selector_id)
            if source is None or not source.get("selector_type"):
                continue
            value = source["search"].get("selector_value")
            counts: dict = {}
            if value:
                same = {"term": {"normalized_value": value}}
                response = await self.client.search(
                    index=MENTIONS.alias,
                    query=same,
                    size=0,
                    track_total_hits=True,
                    aggs={
                        "evidence": {
                            "filter": bool_query(
                                must_not=[{"prefix": {"field_path": p}} for p in (*_SENT, *_RECEIVED)]
                            ),
                            "aggs": {
                                "extractors": {
                                    "terms": {"field": "extractor", "size": 50},
                                    "aggs": {
                                        "files": {"cardinality": {"field": "search.source"}},
                                        "source": {"terms": {"field": "search.source", "size": 1}},
                                        "copy": {
                                            "terms": {
                                                "field": "search.copy_file_id",
                                                "size": 1,
                                                "order": {"_key": "asc"},
                                            }
                                        },
                                        "in_text": {
                                            "filter": {"term": {"mentioned_type": MentionedType.EXTRACTED_TEXT.value}},
                                            "aggs": {"focus": {"min": {"field": "start_offset"}}},
                                        },
                                    },
                                }
                            },
                        }
                    },
                )
                counts = {
                    "mention_count": response["hits"]["total"]["value"],
                    "sources": [
                        _selector_source(bucket)
                        for bucket in response["aggregations"]["evidence"]["extractors"]["buckets"]
                    ],
                }
                for name, prefixes in (("sent_count", _SENT), ("received_count", _RECEIVED)):
                    role = bool_query(should=[{"prefix": {"field_path": p}} for p in prefixes], minimum_should_match=1)
                    counts[name] = await distinct_count(
                        self.client, MENTIONS.alias, query=bool_query(filters=[same, role]), field_name="search.source"
                    )
            out.append(
                SelectorMention(
                    entity_id=selector_id,
                    selector_type=source["selector_type"],
                    selector_subtype=source.get("selector_subtype"),
                    normalized_value=value,
                    **counts,
                )
            )
        return out

    @override
    async def list_related(
        self, entity_id: str, params: RelatedEntitySearchParameters
    ) -> PaginatedRelatedEntitiesResponse:

        legs = []
        if params.direction in ("both", "out"):
            legs.append(("out", "src_entity_id", "dst_entity_id"))
        if params.direction in ("both", "in"):
            legs.append(("in", "dst_entity_id", "src_entity_id"))
        edges = []
        for direction, anchor, neighbour in legs:
            query = bool_query(
                filters=[{"term": {anchor: entity_id}}, *term("relationship_type", params.relationship_type)],
                must_not=terms("relationship_type", [t.value for t in LOW_SIGNAL_RELATIONSHIPS]),
            )
            async for edge in scan_sources(
                self.client,
                RELATIONSHIPS.alias,
                query=query,
                includes=[
                    "id",
                    neighbour,
                    "relationship_type",
                    "attributes",
                    "weight",
                    "date_created",
                    "date_observed_start",
                    "date_observed_end",
                ],
            ):
                edges.append({**edge, "direction": direction, "neighbour_id": edge[neighbour]})
        neighbours = await mget_sources(self.client, self.index, [e["neighbour_id"] for e in edges])
        kept: list[dict[str, Any]] = [
            e
            for e in edges
            if e["neighbour_id"] in neighbours
            and (params.entity_type is None or neighbours[e["neighbour_id"]]["entity_type"] == params.entity_type.value)
            and (
                params.exclude_entity_type is None
                or neighbours[e["neighbour_id"]]["entity_type"] != params.exclude_entity_type.value
            )
        ]

        def tie(e: dict) -> tuple:
            return e["neighbour_id"], e["direction"], RelationshipType(e["relationship_type"]).name

        def name(e: dict) -> bytes:
            return (neighbours[e["neighbour_id"]].get("display_name_normalized") or "").encode()

        if params.sort == RelatedEntitySort.WEIGHT:
            kept.sort(key=lambda e: (-(e.get("weight") or 0.0), name(e), *tie(e)))
        elif params.sort == RelatedEntitySort.RECENT:
            kept.sort(key=lambda e: tie(e))
            kept.sort(key=lambda e: e["date_created"], reverse=True)
        else:
            kept.sort(key=lambda e: (name(e), *tie(e)))
        page = kept[(params.page - 1) * params.limit : params.page * params.limit]
        related = [
            RelatedEntity(
                relationship_id=e.get("id"),
                date_observed_start=e.get("date_observed_start"),
                date_observed_end=e.get("date_observed_end"),
                relationship_type=RelationshipType(e["relationship_type"]),
                direction=e["direction"],
                attributes=e.get("attributes") or {},
                entity=EntitySummary.model_validate(from_source(neighbours[e["neighbour_id"]], Entity).model_dump()),
                weight=int(e["weight"]) if e.get("weight") is not None else None,
            )
            for e in page
        ]
        selectors = [n.entity.id for n in related if n.entity.entity_type == EntityType.SELECTOR]
        if selectors:
            detail = {c.entity_id: c for c in await self._selector_mentions(selectors)}
            for n in related:
                if (match := detail.get(n.entity.id)) is not None:
                    n.mention_count = match.mention_count
                    n.selector_type = match.selector_type
                    n.selector_subtype = match.selector_subtype
                    n.normalized_value = match.normalized_value
        return PaginatedRelatedEntitiesResponse(total=len(kept), page=params.page, limit=params.limit, data=related)

    @override
    async def organization_structure(self, entity_id: str, *, limit: int = 200) -> OrganizationStructure:

        return await organization.structure(self.client, entity_id, limit=limit)

    @override
    async def organization_tree(self, entity_id: str, *, dataset_ids: list[str] | None = None) -> OrganizationTree:

        return await organization.tree(self.client, entity_id, dataset_ids=dataset_ids)

    @override
    async def organization_people(
        self, entity_id: str, request: OrganizationPeopleParameters
    ) -> PaginatedOrganizationPeople:

        return await organization.people(self.client, entity_id, request)

    @override
    async def organization_suggestions(
        self, entity_id: str, *, dataset_ids: list[str] | None = None, limit: int = 100
    ) -> list[OrganizationSuggestion]:

        return await organization.suggestions(self.client, entity_id, dataset_ids=dataset_ids, limit=limit)

    @override
    @planned
    async def same_name_elsewhere(
        self, *, dataset_id: str, names: list[str], readable: list[str] | None, limit: int = 3
    ) -> dict[str, list[NameElsewhere]]:
        raise NotImplementedError

    @override
    @planned
    async def restricted_evidence(self, entity_id: str, *, readable: list[str]) -> list[RestrictedEvidence]:
        raise NotImplementedError

    @override
    @planned
    async def create_entity(
        self,
        entity: EntityCreate,
        detail: OrganizationCreate | LocationCreate | SelectorCreate | None = None,
        *,
        source: TagSource | None = None,
    ) -> Entity:
        raise NotImplementedError

    @override
    @planned
    async def update_entity(self, entity_id: str, data: EntityUpdate, *, user_id: str) -> Entity | None:
        raise NotImplementedError

    @override
    @planned
    async def add_event(self, event_id: str) -> Entity:
        raise NotImplementedError

    @override
    @planned
    async def remove_event(self, event_id: str) -> Removed:
        raise NotImplementedError

    @override
    @planned
    async def delete_entity(self, entity_id: str) -> Removed:
        raise NotImplementedError

    @override
    @planned
    async def attach_to_dataset(self, *, entity_ids: list[str], dataset_id: str) -> int:
        raise NotImplementedError

    @override
    @planned
    async def detach_from_dataset(self, entity_id: str, *, dataset_id: str) -> bool:
        raise NotImplementedError

    @override
    @planned
    async def attribute_values(self, entity_id: str) -> list[EntityAttributeValues]:
        raise NotImplementedError

    @override
    @planned
    async def same_phone(self, entity_id: str, *, min_digits: int = 7) -> list[Entity]:
        raise NotImplementedError

    @override
    @planned
    async def get_or_create_selector(
        self,
        *,
        dataset_ids: list[str],
        selector_type: SelectorType,
        raw_value: str,
        normalized_value: str,
        selector_subtype: SelectorSubtype | None = None,
        region_hint: str | None = None,
        display_name: str | None = None,
        attributes: dict[str, str] | None = None,
    ) -> tuple[Entity, bool]:
        raise NotImplementedError

    @override
    @planned
    async def promote_entity(self, entity_id: str, *, reviewed_by: str | None = None) -> Entity | None:
        raise NotImplementedError

    @override
    @planned
    async def retype_entity(self, entity_id: str, entity_type: EntityType) -> dict[str, int] | None:
        raise NotImplementedError

    @override
    @planned
    async def merge_entities(
        self, *, canonical_id: str, provisional_id: str, choices: dict[str, object] | None = None
    ) -> dict[str, int]:
        raise NotImplementedError

    @override
    @planned
    async def update_detail(
        self,
        entity_id: str,
        data: OrganizationUpdate | LocationUpdate | SelectorUpdate | VehicleUpdate,
    ) -> dict | None:
        raise NotImplementedError

    @override
    @planned
    async def set_organization_parent(
        self, entity_id: str, parent_id: str | None, *, reviewed_by: str | None = None
    ) -> None:
        raise NotImplementedError

    @override
    @planned
    async def move_people(
        self, relationship_ids: list[str], *, organization_id: str, reviewed_by: str | None
    ) -> MovePeopleResult:
        raise NotImplementedError

    @override
    @planned
    async def settle_parent_suggestions(self, entity_id: str, parent_id: str | None, *, reviewed_by: str) -> None:
        raise NotImplementedError
