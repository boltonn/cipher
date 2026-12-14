"""Mentions on Elasticsearch: one document per mention, with the file facts its filters need.

`search` carries the file's source tags (for "hide promotions"), whether the mention sits in an email
header (correspondents rank first), the name-group key (`dataset_id|normalized_value`) the Resolve
queue groups by, and a sortable copy of the context snippet.
"""

from collections import Counter
from collections.abc import Collection
from decimal import ROUND_HALF_UP, Decimal
from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.mention import MentionRepository
from cipher.datastores.elasticsearch.read_model import (
    KEYWORD,
    TEXT_ANALYZERS,
    TEXT_FIELD,
    IndexSpec,
    bool_query,
    distinct_count,
    distinct_values,
    document,
    from_source,
    get_source,
    mget_sources,
    scan_sources,
    search_page,
    term,
    terms,
    trigram_similarity,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.postgres.utils import normalize_name
from cipher.names import is_role_address
from cipher.schemas._base.common import SortOrder
from cipher.schemas.content.email import EmailCountRequest, EmailCounts
from cipher.schemas.graph.entity import EntitySortField
from cipher.schemas.graph.mention import (
    EntitySourceFile,
    Mention,
    MentionedType,
    MentionSearchParameters,
    NameGroupCandidate,
    NameGroupSummary,
    PaginatedEntitySourceFilesResponse,
    PaginatedMentionsResponse,
    PaginatedUnresolvedNamesResponse,
    ResolvedName,
    UnresolvedNameGroup,
)
from cipher.schemas.graph.selector import HeaderAddress, SelectorEvidence, SelectorOwner
from elasticsearch import AsyncElasticsearch

MENTIONS = IndexSpec(
    name="mentions",
    analyzers=TEXT_ANALYZERS,
    properties={
        "surface_text": {
            **TEXT_FIELD,
            "fields": {**TEXT_FIELD["fields"], "keyword": {"type": "keyword", "ignore_above": 1024}},
        },
        "context": TEXT_FIELD,
        "attributes": {"type": "object", "enabled": False},
        "bounding_box": {"type": "object", "enabled": False},
        "search": {
            "properties": {
                "source_tags": KEYWORD,
                "is_header": {"type": "boolean"},
                "group_key": KEYWORD,
                "context_key": {"type": "keyword", "ignore_above": 512},
            }
        },
    },
)

_ROWS = """
SELECT m.*, coalesce(f.source_tags, '[]'::jsonb) AS file_source_tags
FROM mention m LEFT JOIN file f ON f.id = m.file_id
WHERE m.id = ANY(:ids)
"""


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    docs = []
    for row in (await session.execute(text(_ROWS), {"ids": ids})).mappings():
        mention = Mention.model_validate(dict(row))
        docs.append(
            (
                mention.id,
                document(
                    mention,
                    source_tags=row["file_source_tags"],
                    is_header=bool(row["field_path"] and row["field_path"].startswith("header.")),
                    group_key=f"{mention.dataset_id}|{mention.normalized_value}" if mention.normalized_value else None,
                    context_key=(row["context"] or "")[:512] or None,
                ),
            )
        )
    return docs


MENTION_PROJECTION = Projection(
    spec=MENTIONS,
    repository="mention",
    build=_build,
    all_ids_sql="SELECT id FROM mention",
    dataset_ids_sql="SELECT id FROM mention WHERE dataset_id = :dataset_id",
    changed_sql=(
        "SELECT id FROM mention WHERE date_updated > :since",
        "SELECT m.id FROM mention m JOIN file f ON f.id = m.file_id WHERE f.date_updated > :since",
    ),
    tables=frozenset({"mention", "file"}),
)


_GROUP_KEY = "m.dataset_id || '|' || m.normalized_value"
_UNRESOLVED_NAME = "m.entity_id IS NULL AND m.entity_attribute = 'name' AND m.normalized_value IS NOT NULL AND length(m.normalized_value) < 400"

NAME_GROUPS = IndexSpec(
    name="name-groups",
    properties={
        "normalized_value": KEYWORD,
        "is_ambiguous": {"type": "boolean"},
        "mention_count": {"type": "integer"},
        "extractors": KEYWORD,
        "search": {
            "properties": {
                "evidence": {
                    "type": "nested",
                    "properties": {
                        "source_tags": KEYWORD,
                        "mention_count": {"type": "integer"},
                        "file_count": {"type": "integer"},
                        "is_correspondent": {"type": "boolean"},
                        "surface": {"type": "keyword", "index": False},
                        "sample_context": {"type": "keyword", "index": False},
                        "sample_surface": {"type": "keyword", "index": False},
                    },
                }
            }
        },
    },
)
"""One document per unresolved name group (the Resolve queue), id `dataset_id|normalized_value`."""

_GROUP_ROWS = f"""
SELECT {_GROUP_KEY} AS key, m.dataset_id, m.normalized_value, coalesce(f.source_tags, '[]'::jsonb) AS source_tags,
       mode() WITHIN GROUP (ORDER BY m.surface_text) AS surface,
       count(*) AS mention_count, count(DISTINCT m.file_id) AS file_count,
       coalesce(bool_or(m.field_path LIKE 'header.%'), false) AS is_correspondent,
       min(m.context COLLATE "C") AS sample_context, (array_agg(m.surface_text ORDER BY m.context COLLATE "C", m.id))[1] AS sample_surface
FROM mention m LEFT JOIN file f ON f.id = m.file_id
WHERE {_UNRESOLVED_NAME} AND {_GROUP_KEY} = ANY(:ids)
GROUP BY 1, 2, 3, 4
"""
_GROUP_TOTALS = f"""
SELECT {_GROUP_KEY} AS key, mode() WITHIN GROUP (ORDER BY m.surface_text) AS surface, min(m.context COLLATE "C") AS sample_context,
       (array_agg(m.surface_text ORDER BY m.context COLLATE "C", m.id))[1] AS sample_surface,
       coalesce(array_agg(DISTINCT m.extractor) FILTER (WHERE m.extractor IS NOT NULL), '{{}}') AS extractors
FROM mention m WHERE {_UNRESOLVED_NAME} AND {_GROUP_KEY} = ANY(:ids) GROUP BY 1
"""


_GROUP_AMBIGUOUS = """
SELECT g.dataset_id || '|' || g.normalized_value AS key FROM name_group g
WHERE g.is_ambiguous AND g.dataset_id || '|' || g.normalized_value = ANY(:ids)
"""


async def _build_groups(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    totals = {row["key"]: row for row in (await session.execute(text(_GROUP_TOTALS), {"ids": ids})).mappings()}
    ambiguous = set((await session.execute(text(_GROUP_AMBIGUOUS), {"ids": ids})).scalars())
    groups: dict[str, dict] = {}
    for row in (await session.execute(text(_GROUP_ROWS), {"ids": ids})).mappings():
        total = totals[row["key"]]
        group = groups.setdefault(
            row["key"],
            {
                "dataset_id": row["dataset_id"],
                "normalized_value": row["normalized_value"],
                "surface": total["surface"],
                "sample_context": total["sample_context"],
                "sample_surface": total["sample_surface"],
                "is_ambiguous": row["key"] in ambiguous,
                "mention_count": 0,
                "extractors": total["extractors"],
                "search": {"evidence": []},
            },
        )
        group["mention_count"] += row["mention_count"]
        group["search"]["evidence"].append(
            {
                k: row[k]
                for k in (
                    "source_tags",
                    "mention_count",
                    "file_count",
                    "is_correspondent",
                    "surface",
                    "sample_context",
                    "sample_surface",
                )
            }
        )
    return list(groups.items())


NAME_GROUP_PROJECTION = Projection(
    spec=NAME_GROUPS,
    repository="mention",
    build=_build_groups,
    all_ids_sql=f"SELECT DISTINCT {_GROUP_KEY} FROM mention m WHERE {_UNRESOLVED_NAME}",
    dataset_ids_sql=f"SELECT DISTINCT {_GROUP_KEY} FROM mention m WHERE {_UNRESOLVED_NAME} AND m.dataset_id = :dataset_id",
    changed_sql=(
        f"SELECT DISTINCT {_GROUP_KEY} FROM mention m WHERE m.normalized_value IS NOT NULL AND m.date_updated > :since",
        f"SELECT DISTINCT {_GROUP_KEY} FROM mention m JOIN file f ON f.id = m.file_id "
        "WHERE m.normalized_value IS NOT NULL AND f.date_updated > :since",
        "SELECT dataset_id || '|' || normalized_value FROM name_group WHERE date_computed > :since",
    ),
    tables=frozenset({"mention", "file", "name_group"}),
)


def _round2(value: float) -> float:
    """Postgres `round(value::numeric, 2)`: half away from zero on the decimal the float prints as."""
    return float(Decimal(repr(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


_HEADER = {"prefix": {"field_path": "header."}}
_SIMILAR_NAME = 0.6
"""pg_trgm similarity a display name needs to count as the same name (as Postgres)."""


class ElasticsearchMentionRepository(MentionRepository):
    """Mention reads over the `cipher-mentions` index."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = MENTIONS.alias

    @override
    async def get_mention(self, mention_id: str) -> Mention | None:
        source = await get_source(self.client, self.index, mention_id)
        return from_source(source, Mention) if source else None

    @override
    async def list_mentions(self, request: MentionSearchParameters) -> PaginatedMentionsResponse:
        filters = [
            *term("entity_id", request.entity_id),
            *term("file_id", request.file_id),
            *term("dataset_id", request.dataset_id),
            *terms("dataset_id", request.dataset_ids),
            *term("mentioned_type", request.mentioned_type),
            *term("provenance", request.provenance),
            *term("entity_type", request.entity_type),
            *term("entity_attribute", request.entity_attribute),
            *term("selector_type", request.selector_type),
            *term("selector_subtype", request.selector_subtype),
            *term("normalized_value", request.normalized_value),
        ]
        if request.resolved is True:
            filters.append({"exists": {"field": "entity_id"}})
        must_not = [{"exists": {"field": "entity_id"}}] if request.resolved is False else []
        direction = "desc" if request.sort_order == SortOrder.DESC else "asc"
        page = await search_page(
            self.client,
            self.index,
            query=bool_query(filters=filters, must_not=must_not),
            sort=[{"date_created": direction}, {"id": "asc"}],
            page=request.page,
            limit=request.limit,
        )
        return PaginatedMentionsResponse(
            total=page.total,
            page=request.page,
            limit=request.limit,
            data=[from_source(s, Mention) for s in page.sources],
        )

    @override
    async def entity_sources(
        self, entity_id: str, *, dataset_ids: list[str] | None, page: int = 1, limit: int = 25
    ) -> PaginatedEntitySourceFilesResponse:
        from cipher.datastores.elasticsearch.repositories.extracted_text import TEXTS
        from cipher.datastores.elasticsearch.repositories.file import FILES

        query = bool_query(
            filters=[
                {"term": {"entity_id": entity_id}},
                {"exists": {"field": "file_id"}},
                *terms("dataset_id", dataset_ids),
            ]
        )
        buckets, after = [], None
        while True:
            response = await self.client.search(
                index=self.index,
                query=query,
                size=0,
                aggs={
                    "files": {
                        "composite": {
                            "sources": [{"file_id": {"terms": {"field": "file_id"}}}],
                            "size": 10_000,
                            **({"after": after} if after else {}),
                        },
                        "aggs": {
                            "extractors": {"terms": {"field": "extractor", "size": 50}},
                            "in_text": {
                                "filter": {"term": {"mentioned_type": MentionedType.EXTRACTED_TEXT.value}},
                                "aggs": {"focus": {"min": {"field": "start_offset"}}},
                            },
                        },
                    }
                },
            )
            agg = response["aggregations"]["files"]
            buckets += agg["buckets"]
            after = agg.get("after_key")
            if not agg["buckets"] or after is None:
                break
        metadata: dict[str, dict] = {}
        file_ids = [b["key"]["file_id"] for b in buckets]
        for start in range(0, len(file_ids), 5_000):
            texts = await self.client.mget(
                index=TEXTS.alias,
                ids=file_ids[start : start + 5_000],
                source_includes=["metadata.title", "metadata.date_sent", "metadata.date_content_created"],
            )
            metadata |= {d["_id"]: d["_source"].get("metadata") or {} for d in texts["docs"] if d.get("found")}

        def content_date(file_id: str) -> str:
            meta = metadata.get(file_id, {})
            return meta.get("date_sent") or meta.get("date_content_created") or ""

        ordered = sorted(buckets, key=lambda b: b["key"]["file_id"])
        ordered.sort(key=lambda b: content_date(b["key"]["file_id"]), reverse=True)
        page_buckets = ordered[(page - 1) * limit : page * limit]
        files = await mget_sources(self.client, FILES.alias, [b["key"]["file_id"] for b in page_buckets])
        data = []
        for bucket in page_buckets:
            file_id = bucket["key"]["file_id"]
            if (file := files.get(file_id)) is None:
                continue
            meta = metadata.get(file_id, {})
            focus = bucket["in_text"]["focus"]["value"]
            data.append(
                EntitySourceFile(
                    file_id=file_id,
                    dataset_id=file["dataset_id"],
                    filename=file["filename"],
                    filetype_group=file["filetype_group"],
                    title=meta.get("title"),
                    date_content=content_date(file_id) or None,
                    extractors=sorted(b["key"] for b in bucket["extractors"]["buckets"]),
                    mention_count=bucket["doc_count"],
                    focus_offset=None if focus is None else int(focus),
                )
            )
        return PaginatedEntitySourceFilesResponse(total=len(buckets), page=page, limit=limit, data=data)

    @override
    async def unresolved_name_group_page(
        self,
        *,
        dataset_ids: list[str],
        query: str | None = None,
        has_resolution: bool | None = None,
        entity_id: str | None = None,
        exclude_source_tags: list[str] | None = None,
        ambiguous: bool = False,
        min_mentions: int = 1,
        extractors: list[str] | None = None,
        sort_by: EntitySortField = EntitySortField.EVIDENCE,
        limit: int = 25,
        page: int = 1,
    ) -> PaginatedUnresolvedNamesResponse:
        from cipher.datastores.elasticsearch.repositories.entity_match import pending_group_keys

        filters = [*terms("dataset_id", dataset_ids)]
        must_not: list[dict] = []
        (filters if ambiguous else must_not).append({"term": {"is_ambiguous": True}})
        if min_mentions > 1:
            filters.append({"range": {"mention_count": {"gte": min_mentions}}})
        filters += terms("extractors", extractors)
        if query and query.strip():
            filters.append({"wildcard": {"normalized_value": {"value": f"*{query.strip().lower()}*"}}})
        if entity_id or has_resolution is not None:
            keys = await pending_group_keys(self.client, dataset_ids=dataset_ids, entity_id=entity_id)
            (filters if entity_id or has_resolution else must_not).append({"ids": {"values": keys}})
        kept = bool_query(must_not=terms("search.evidence.source_tags", exclude_source_tags))
        nested = {"path": "search.evidence", "filter": kept}
        if exclude_source_tags:
            filters.append({"nested": {"path": "search.evidence", "query": kept}})
        response = await self.client.search(
            index=NAME_GROUPS.alias,
            query=bool_query(filters=filters, must_not=must_not),
            sort=[
                *{
                    EntitySortField.MENTION_COUNT: [
                        {"search.evidence.mention_count": {"order": "desc", "mode": "sum", "nested": nested}}
                    ],
                    EntitySortField.FILE_COUNT: [
                        {"search.evidence.file_count": {"order": "desc", "mode": "sum", "nested": nested}},
                        {"search.evidence.mention_count": {"order": "desc", "mode": "sum", "nested": nested}},
                    ],
                    EntitySortField.DISPLAY_NAME: [],
                }.get(
                    sort_by,
                    [
                        {"search.evidence.is_correspondent": {"order": "desc", "mode": "max", "nested": nested}},
                        {"search.evidence.file_count": {"order": "desc", "mode": "sum", "nested": nested}},
                        {"search.evidence.mention_count": {"order": "desc", "mode": "sum", "nested": nested}},
                    ],
                ),
                {"normalized_value": "asc"},
            ],
            from_=(page - 1) * limit,
            size=limit,
            track_total_hits=True,
        )
        data = []
        for hit in response["hits"]["hits"]:
            source = hit["_source"]
            rows = [
                r
                for r in source["search"]["evidence"]
                if not (exclude_source_tags and set(r["source_tags"]) & set(exclude_source_tags))
            ]
            if exclude_source_tags:
                surface = max(rows, key=lambda r: r["mention_count"])["surface"]
                sample = min(rows, key=lambda r: (r["sample_context"] is None, r["sample_context"] or ""))
                sample_context, sample_surface = sample["sample_context"], sample["sample_surface"]
            else:
                surface, sample_context, sample_surface = (
                    source["surface"],
                    source["sample_context"],
                    source["sample_surface"],
                )
            data.append(
                UnresolvedNameGroup(
                    dataset_id=source["dataset_id"],
                    normalized_value=source["normalized_value"],
                    surface=surface,
                    mention_count=sum(r["mention_count"] for r in rows),
                    file_count=sum(r["file_count"] for r in rows),
                    is_correspondent=any(r["is_correspondent"] for r in rows),
                    sample_context=sample_context,
                    sample_surface=sample_surface,
                )
            )
        return PaginatedUnresolvedNamesResponse(
            total=response["hits"]["total"]["value"], page=page, limit=limit, data=data
        )

    @override
    async def names_for_entity(self, entity_id: str, *, limit: int = 50) -> list[ResolvedName]:
        response = await self.client.search(
            index=self.index,
            query=bool_query(
                filters=[
                    {"term": {"entity_id": entity_id}},
                    {"term": {"entity_attribute": "name"}},
                    {"exists": {"field": "normalized_value"}},
                ]
            ),
            size=0,
            aggs={
                "names": {
                    "terms": {"field": "normalized_value", "size": limit},
                    "aggs": {"surface": {"terms": {"field": "surface_text.keyword", "size": 1}}},
                }
            },
        )
        return [
            ResolvedName(
                normalized_value=b["key"],
                surface=b["surface"]["buckets"][0]["key"] if b["surface"]["buckets"] else b["key"],
                mention_count=b["doc_count"],
            )
            for b in response["aggregations"]["names"]["buckets"]
        ]

    @override
    async def selector_evidence(self, selector_ids: list[str]) -> list[SelectorEvidence]:
        from cipher.datastores.elasticsearch.repositories.entity import ENTITIES
        from cipher.datastores.elasticsearch.repositories.graph import RELATIONSHIPS

        if not selector_ids:
            return []
        selectors = await mget_sources(self.client, ENTITIES.alias, selector_ids)
        owners: dict[str, set[tuple[str, str]]] = {}
        async for edge in scan_sources(
            self.client,
            RELATIONSHIPS.alias,
            query=bool_query(
                filters=[{"term": {"relationship_type": "has_selector"}}, *terms("dst_entity_id", selector_ids)]
            ),
            includes=["src_entity_id", "dst_entity_id", "source"],
        ):
            owners.setdefault(edge["dst_entity_id"], set()).add((edge["src_entity_id"], edge["source"]))
        owner_names = await mget_sources(
            self.client, ENTITIES.alias, sorted({owner for pairs in owners.values() for owner, _ in pairs})
        )
        evidence = []
        for selector_id in selector_ids:
            if selector_id not in selectors:
                continue
            slots = await self._header_slots(bool_query(filters=[{"term": {"entity_id": selector_id}}, _HEADER]))
            names = await self._names_in_slots(slots)
            ranked = sorted(names.items(), key=lambda pair: (-pair[1], pair[0].encode()))[:4]
            linked = sorted(
                (
                    SelectorOwner(entity_id=owner, display_name=owner_names[owner]["display_name"], source=source)
                    for owner, source in owners.get(selector_id, set())
                    if owner in owner_names
                ),
                key=lambda owner: (owner.display_name.encode(), owner.entity_id, owner.source),
            )
            display_name = selectors[selector_id]["display_name"]
            evidence.append(
                SelectorEvidence(
                    entity_id=selector_id,
                    display_name=display_name,
                    email_count=len({file_id for file_id, _ in slots}),
                    names=[name for name, _ in ranked],
                    linked_to=linked,
                    is_role_address=is_role_address(display_name),
                )
            )
        return evidence

    async def _header_slots(self, query: dict) -> Counter[tuple[str, str]]:
        """(file id, header field) of the mentions matching `query`, with how many each slot has."""
        return Counter(
            [
                (m["file_id"], m["field_path"])
                async for m in scan_sources(self.client, self.index, query=query, includes=["file_id", "field_path"])
            ]
        )

    async def _slot_mentions(self, slots: Collection[tuple[str, str]], *, selector: bool) -> list[dict]:
        """The display-name (or address) mentions sharing those header slots."""
        if not slots:
            return []
        found = []
        files = sorted({file_id for file_id, _ in slots})
        for start in range(0, len(files), 10_000):
            query = bool_query(
                filters=[*terms("file_id", files[start : start + 10_000]), _HEADER],
                must_not=[] if selector else [{"exists": {"field": "selector_type"}}],
            )
            if selector:
                query = bool_query(
                    filters=[query, {"term": {"selector_type": "email"}}, {"exists": {"field": "entity_id"}}]
                )
            async for m in scan_sources(
                self.client, self.index, query=query, includes=["file_id", "field_path", "surface_text", "entity_id"]
            ):
                if (m["file_id"], m["field_path"]) in slots:
                    found.append(m)
        return found

    async def _names_in_slots(self, slots: Counter[tuple[str, str]]) -> Counter[str]:
        """Display names in those slots, each counted once per selector mention there (as the SQL join does)."""
        names: Counter[str] = Counter()
        for m in await self._slot_mentions(slots, selector=False):
            names[m["surface_text"]] += slots[(m["file_id"], m["field_path"])]
        return names

    @override
    async def count_emails(self, request: EmailCountRequest) -> EmailCounts:
        from cipher.datastores.elasticsearch.repositories.emails import count_emails

        return await count_emails(self.client, request)

    @override
    async def header_addresses_for_name(
        self, *, name: str, dataset_id: str | None, exclude_owner: str | None = None, limit: int = 6
    ) -> list[HeaderAddress]:
        from cipher.datastores.elasticsearch.repositories.entity import ENTITIES
        from cipher.datastores.elasticsearch.repositories.graph import RELATIONSHIPS

        key = normalize_name(name)
        display_names = bool_query(
            filters=[_HEADER, *term("dataset_id", dataset_id)], must_not=[{"exists": {"field": "selector_type"}}]
        )
        values = await distinct_values(self.client, self.index, query=display_names, field_name="normalized_value")
        similar = [value for value in values if trigram_similarity(value, key) >= _SIMILAR_NAME]
        if not similar:
            return []
        named = [
            m
            async for m in scan_sources(
                self.client,
                self.index,
                query=bool_query(filters=[display_names, *terms("normalized_value", similar)]),
                includes=["file_id", "field_path", "surface_text"],
            )
        ]
        by_slot: dict[tuple[str, str], list[dict]] = {}
        for m in named:
            by_slot.setdefault((m["file_id"], m["field_path"]), []).append(m)
        addresses: dict[str, dict] = {}
        for address in await self._slot_mentions(set(by_slot), selector=True):
            group = addresses.setdefault(address["entity_id"], {"names": set(), "files": set()})
            for m in by_slot[(address["file_id"], address["field_path"])]:
                group["names"].add(m["surface_text"])
                group["files"].add(m["file_id"])
        owned = set()
        if exclude_owner:
            owned = {
                edge["dst_entity_id"]
                async for edge in scan_sources(
                    self.client,
                    RELATIONSHIPS.alias,
                    query=bool_query(
                        filters=[
                            {"term": {"relationship_type": "has_selector"}},
                            {"term": {"src_entity_id": exclude_owner}},
                        ]
                    ),
                    includes=["dst_entity_id"],
                )
            }
        kept = {a: g for a, g in addresses.items() if a != exclude_owner and a not in owned}
        ranked = sorted(kept, key=lambda a: (-len(kept[a]["files"]), a))[:limit]
        entities = await mget_sources(self.client, ENTITIES.alias, ranked)
        owners: dict[str, set[str]] = {}
        async for edge in scan_sources(
            self.client,
            RELATIONSHIPS.alias,
            query=bool_query(
                filters=[{"term": {"relationship_type": "has_selector"}}, *terms("dst_entity_id", ranked)]
            ),
            includes=["src_entity_id", "dst_entity_id"],
        ):
            owners.setdefault(edge["dst_entity_id"], set()).add(edge["src_entity_id"])
        owner_names = await mget_sources(
            self.client, ENTITIES.alias, sorted({o for os_ in owners.values() for o in os_})
        )
        result = []
        for address_id in ranked:
            if address_id not in entities:
                continue
            linked = sorted(
                {owner_names[o]["display_name"] for o in owners.get(address_id, ()) if o in owner_names}, key=str.encode
            )
            result.append(
                HeaderAddress(
                    entity_id=address_id,
                    address=entities[address_id]["display_name"],
                    names=sorted(kept[address_id]["names"], key=str.encode)[:3],
                    email_count=len(kept[address_id]["files"]),
                    linked_to=", ".join(linked) or None,
                )
            )
        return result

    @override
    async def name_group(
        self, *, name: str, dataset_id: str | None, candidate_limit: int = 5
    ) -> NameGroupSummary | None:
        from cipher.datastores.elasticsearch.repositories.entity import ENTITIES
        from cipher.datastores.elasticsearch.repositories.entity_match import ENTITY_MATCHES

        folded = normalize_name(name)
        spellings = sorted({name.strip().lower(), folded})
        scope = [*terms("normalized_value", spellings), *term("dataset_id", dataset_id)]
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=scope),
            size=0,
            track_total_hits=True,
            aggs={"unresolved": {"missing": {"field": "entity_id"}}},
        )
        mentions = response["hits"]["total"]["value"]
        if not mentions:
            return None
        files = await distinct_count(self.client, self.index, query=bool_query(filters=scope), field_name="file_id")
        matches = await self.client.search(
            index=ENTITY_MATCHES.alias,
            query=bool_query(
                filters=[*scope, {"term": {"status": "pending"}}],
                must_not=[{"exists": {"field": "mention_id"}}],
            ),
            size=10_000,
            source_includes=["entity_id", "similarity_score"],
        )
        hits = [hit["_source"] for hit in matches["hits"]["hits"]]
        names = await mget_sources(self.client, ENTITIES.alias, [h["entity_id"] for h in hits])
        best: dict[str, float] = {}
        for hit in hits:
            if hit["entity_id"] in names:
                display = names[hit["entity_id"]]["display_name"]
                best[display] = max(best.get(display, hit["similarity_score"]), hit["similarity_score"])
        ranked = sorted(best.items(), key=lambda pair: (-pair[1], pair[0].encode()))[:candidate_limit]
        return NameGroupSummary(
            value=folded,
            mentions=mentions,
            files=files,
            unresolved_mentions=response["aggregations"]["unresolved"]["doc_count"],
            pending_candidates=[NameGroupCandidate(name=display, score=_round2(score)) for display, score in ranked],
        )
