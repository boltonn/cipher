"""Tags on Elasticsearch: every source's decision per target, tag names and statistics.

Each document is the `Tag` row Postgres returns, plus `search`: the labelling user's display name and
the change time in microseconds (exact under `max`, unlike dates).
"""

from datetime import UTC, datetime, timedelta
from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.tag import TagRepository
from cipher.datastores.elasticsearch.indices import TAGS
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    search_page,
    terms,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.registry import planned
from cipher.schemas._base.common import ModelTagType
from cipher.schemas.interaction.tag import (
    Tag,
    TagDefinition,
    TagDefinitionCreate,
    TagDefinitionUpdate,
    TagPublic,
    TagSourceType,
    TagStats,
    TagStepStatus,
    TagTargetType,
)
from elasticsearch import AsyncElasticsearch

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


_ROWS = """
SELECT t.*, u.name AS user_name FROM tag t
LEFT JOIN "user" u ON t.source_type = 'USER' AND u.id = t.source_name
WHERE t.id = ANY(:ids)
"""


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    docs = []
    for row in (await session.execute(text(_ROWS), {"ids": ids})).mappings():
        tag = Tag.model_validate(dict(row))
        micros = (tag.date_updated - _EPOCH) // timedelta(microseconds=1)
        docs.append((tag.id, document(tag, user_name=row["user_name"], date_updated_us=micros)))
    return docs


TAG_PROJECTION = Projection(
    spec=TAGS,
    repository="tag",
    build=_build,
    all_ids_sql="SELECT id FROM tag",
    changed_sql=(
        "SELECT id FROM tag WHERE date_updated > :since",
        "SELECT t.id FROM tag t JOIN \"user\" u ON u.id = t.source_name AND t.source_type = 'USER' "
        "WHERE u.date_updated > :since",
    ),
    tables=frozenset({"tag", "user"}),
)


def _include_containing(value: str) -> str:
    """A case-insensitive terms `include` regex for names containing `value`."""
    special = '.?+*|{}[]()"\\#@&<>~'
    parts = [
        f"[{c.lower()}{c.upper()}]" if c.lower() != c.upper() else ("\\" + c if c in special else c) for c in value
    ]
    return ".*" + "".join(parts) + ".*"


class ElasticsearchTagRepository(TagRepository):
    """Tag reads over the `cipher-tags` index."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = TAGS.alias

    @override
    async def list_for_target(self, *, target_type: TagTargetType, target_id: str) -> list[TagPublic]:
        found = await search_page(
            self.client,
            self.index,
            query=bool_query(
                filters=[{"term": {"target_type": target_type.value}}, {"term": {"target_id": target_id}}]
            ),
            sort=[{"date_updated": "desc"}, {"id": "asc"}],
            limit=10_000,
            source_excludes=["search.date_updated_us"],
        )
        return [
            TagPublic(
                **from_source(source, Tag).model_dump(),
                source_display_name=source["search"].get("user_name") or source["source_name"],
            )
            for source in found.sources
        ]

    @override
    async def label_authors(
        self, *, target_type: TagTargetType, target_ids: list[str], tag: str, exclude_user_id: str
    ) -> list[str]:
        response = await self.client.search(
            index=self.index,
            query=bool_query(
                filters=[
                    {"term": {"target_type": target_type.value}},
                    *terms("target_id", target_ids),
                    {"term": {"tag": tag}},
                    {"exists": {"field": "label"}},
                    {"term": {"source_type": TagSourceType.USER.value}},
                ],
                must_not=[{"term": {"source_name": exclude_user_id}}],
            ),
            size=0,
            aggs={"names": {"terms": {"field": "search.user_name", "size": 10_000, "order": {"_key": "asc"}}}},
        )
        return [b["key"] for b in response["aggregations"]["names"]["buckets"]]

    @override
    async def names(self, *, target_type: TagTargetType, query: str | None = None, limit: int = 50) -> list[str]:
        response = await self.client.search(
            index=self.index,
            query={"term": {"target_type": target_type.value}},
            size=0,
            aggs={
                "names": {
                    "terms": {
                        "field": "tag",
                        "size": limit,
                        "order": [{"_count": "desc"}, {"_key": "asc"}],
                        **({"include": _include_containing(query)} if query else {}),
                    }
                }
            },
        )
        return [b["key"] for b in response["aggregations"]["names"]["buckets"]]

    @override
    async def stats(self, *, user_id: str, limit: int = 200) -> list[TagStats]:
        user = {"term": {"source_type": TagSourceType.USER.value}}
        response = await self.client.search(
            index=self.index,
            size=0,
            aggs={
                "tags": {
                    "multi_terms": {
                        "terms": [{"field": "tag"}, {"field": "target_type"}],
                        "size": limit,
                        "order": [{"_count": "desc"}, {"_key": "asc"}],
                    },
                    "aggs": {
                        "by_you": {"filter": bool_query(filters=[user, {"term": {"source_name": user_id}}])},
                        "last": {"max": {"field": "search.date_updated_us"}},
                    },
                }
            },
        )
        buckets = response["aggregations"]["tags"]["buckets"]
        targets = await self._distinct_targets(
            [tuple(b["key"]) for b in buckets],
            kinds={
                "labelled": bool_query(filters=[user, {"term": {"label": ModelTagType.POSITIVE.value}}]),
                "rejected": bool_query(filters=[user, {"term": {"label": ModelTagType.NEGATIVE.value}}]),
                "predicted": {"term": {"source_type": TagSourceType.MODEL.value}},
            },
        )
        return [
            TagStats(
                tag=b["key"][0],
                target_type=TagTargetType(b["key"][1]),
                **targets[tuple(b["key"])],
                by_you=b["by_you"]["doc_count"],
                date_last_used=_EPOCH + timedelta(microseconds=int(b["last"]["value"])),
            )
            for b in buckets
        ]

    async def _distinct_targets(self, keys: list[tuple[str, str]], *, kinds: dict[str, dict]) -> dict[tuple, dict]:
        """Exact count of distinct targets per (tag, target type) and kind of decision (`cardinality` estimates)."""
        counts = {key: dict.fromkeys(kinds, 0) for key in keys}
        if not keys:
            return counts
        sources = [{name: {"terms": {"field": name}}} for name in ("tag", "target_type", "target_id")]
        after = None
        while True:
            response = await self.client.search(
                index=self.index,
                query=bool_query(filters=terms("tag", sorted({tag for tag, _ in keys}))),
                size=0,
                aggs={
                    "targets": {
                        "composite": {"sources": sources, "size": 10_000, **({"after": after} if after else {})},
                        "aggs": {kind: {"filter": query} for kind, query in kinds.items()},
                    }
                },
            )
            page = response["aggregations"]["targets"]
            for bucket in page["buckets"]:
                key = (bucket["key"]["tag"], bucket["key"]["target_type"])
                if key in counts:
                    for kind in kinds:
                        counts[key][kind] += bucket[kind]["doc_count"] > 0
            after = page.get("after_key")
            if not page["buckets"] or after is None:
                return counts

    @override
    @planned
    async def step_status(
        self, *, target_type: TagTargetType, target_id: str, dataset_ids: list[str] | None = None
    ) -> list[TagStepStatus]:
        raise NotImplementedError

    @override
    @planned
    async def definitions(self, *, target_type: TagTargetType) -> list[TagDefinition]:
        raise NotImplementedError

    @override
    @planned
    async def define(self, definition: TagDefinitionCreate, *, user_id: str) -> TagDefinition:
        raise NotImplementedError

    @override
    @planned
    async def update_definition(self, change: TagDefinitionUpdate) -> None:
        raise NotImplementedError
