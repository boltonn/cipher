"""Events on Elasticsearch: the calendar, the event list, filter options and an event's links.

Each document is the `Event` Postgres returns, plus `search`: its participants and places as nested
rows (with the linked entity's and location's names, so name filters and option lists run here), the
full participant and place records for the event page, the lowercased title and the enum member names
for sorting, and the UTC start month.
"""

from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.event import EventRepository, ranked_options
from cipher.datastores.elasticsearch.read_model import (
    KEYWORD,
    NOT_INDEXED,
    IndexSpec,
    bool_query,
    document,
    from_source,
    get_source,
    search_page,
    term,
    terms,
)
from cipher.datastores.elasticsearch.repositories.entity import ENTITIES
from cipher.datastores.elasticsearch.sync import Projection
from cipher.schemas._base.common import SortOrder
from cipher.schemas.graph.event import (
    Event,
    EventMonthCount,
    EventParticipantOption,
    EventPlaceOption,
    EventSearchParameters,
    EventSortField,
    EventWithLinks,
    PaginatedEventsResponse,
)
from cipher.schemas.graph.event_participant import EventParticipant
from cipher.schemas.graph.event_place import EventPlace
from cipher.schemas.graph.ontology import EntityType
from elasticsearch import AsyncElasticsearch

_LONG_KEYWORD = {"type": "keyword", "ignore_above": 8000}
_BUCKETS = 65_536

EVENTS = IndexSpec(
    name="events",
    properties={
        "title": _LONG_KEYWORD,
        "date_precision": KEYWORD,
        "summary": {"type": "text", "index": False},
        "notes": {"type": "text", "index": False},
        "details": NOT_INDEXED,
        "confidence": {"type": "double"},
        "search": {
            "properties": {
                "title_lower": _LONG_KEYWORD,
                "event_type_name": KEYWORD,
                "status_name": KEYWORD,
                "month": KEYWORD,
                "participants": {
                    "type": "nested",
                    "properties": {
                        "entity_id": KEYWORD,
                        "entity_name": _LONG_KEYWORD,
                        "raw_name": _LONG_KEYWORD,
                        "raw_email": _LONG_KEYWORD,
                        "raw": _LONG_KEYWORD,
                        "raw_key": _LONG_KEYWORD,
                    },
                },
                "places": {
                    "type": "nested",
                    "properties": {
                        "location_id": KEYWORD,
                        "location_name": _LONG_KEYWORD,
                        "location_label": _LONG_KEYWORD,
                        "raw_text": _LONG_KEYWORD,
                        "raw_key": _LONG_KEYWORD,
                    },
                },
                "participant_rows": NOT_INDEXED,
                "place_rows": NOT_INDEXED,
            }
        },
    },
)

_EVENTS = """
SELECT e.*, lower(e.title) AS title_lower, to_char(timezone('UTC', e.date_start), 'YYYY-MM') AS month
FROM event e WHERE e.id = ANY(:ids)
"""
_PARTICIPANTS = """
SELECT p.*, en.display_name AS entity_name, coalesce(p.raw_name, p.raw_email) AS raw,
       lower(trim(coalesce(p.raw_name, p.raw_email))) AS raw_key
FROM event_participant p LEFT JOIN entity en ON en.id = p.entity_id
WHERE p.event_id = ANY(:ids) ORDER BY p.date_created, p.id
"""
_PLACES = """
SELECT p.*, l.name AS location_name, coalesce(l.name, l.address, l.city) AS location_label,
       lower(trim(p.raw_text)) AS raw_key
FROM event_place p LEFT JOIN location l ON l.id = p.location_id
WHERE p.event_id = ANY(:ids) ORDER BY p.date_created, p.id
"""


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    participants: dict[str, list] = {}
    for row in (await session.execute(text(_PARTICIPANTS), {"ids": ids})).mappings():
        participants.setdefault(row["event_id"], []).append(row)
    places: dict[str, list] = {}
    for row in (await session.execute(text(_PLACES), {"ids": ids})).mappings():
        places.setdefault(row["event_id"], []).append(row)
    docs = []
    for row in (await session.execute(text(_EVENTS), {"ids": ids})).mappings():
        event = Event.model_validate(dict(row))
        who, where = participants.get(event.id, []), places.get(event.id, [])
        docs.append(
            (
                event.id,
                document(
                    event,
                    title_lower=row["title_lower"],
                    event_type_name=event.event_type.name,
                    status_name=event.status.name,
                    month=row["month"],
                    participants=[
                        {k: p[k] for k in ("entity_id", "entity_name", "raw_name", "raw_email", "raw", "raw_key")}
                        for p in who
                    ],
                    places=[
                        {k: p[k] for k in ("location_id", "location_name", "location_label", "raw_text", "raw_key")}
                        for p in where
                    ],
                    participant_rows=[EventParticipant.model_validate(dict(p)).model_dump(mode="json") for p in who],
                    place_rows=[EventPlace.model_validate(dict(p)).model_dump(mode="json") for p in where],
                ),
            )
        )
    return docs


EVENT_PROJECTION = Projection(
    spec=EVENTS,
    repository="event",
    build=_build,
    all_ids_sql="SELECT id FROM event",
    dataset_ids_sql="SELECT id FROM event WHERE dataset_id = :dataset_id",
    changed_sql=(
        "SELECT id FROM event WHERE date_updated > :since",
        "SELECT event_id FROM event_participant WHERE date_updated > :since",
        "SELECT event_id FROM event_place WHERE date_updated > :since",
        "SELECT p.event_id FROM event_participant p JOIN entity e ON e.id = p.entity_id WHERE e.date_updated > :since",
        "SELECT p.event_id FROM event_place p JOIN location l ON l.id = p.location_id WHERE l.date_updated > :since",
    ),
    tables=frozenset({"event", "event_participant", "event_place", "entity", "location"}),
)


def _contains(value: str) -> str:
    return "*" + value.replace("\\", "\\\\").replace("*", "\\*").replace("?", "\\?") + "*"


def _like(field_name: str, value: str) -> dict:
    """Postgres `ILIKE '%value%'`."""
    return {"wildcard": {field_name: {"value": _contains(value), "case_insensitive": True}}}


def _nested(path: str, query: dict) -> dict:
    return {"nested": {"path": path, "query": query}}


def _scope(dataset_ids: list[str] | None) -> list[dict]:
    return terms("dataset_id", dataset_ids or None)


def _filters(params: EventSearchParameters) -> list[dict]:
    filters = [*_scope(params.dataset_ids), *term("file_id", params.file_id), *term("event_type", params.event_type)]
    filters += [*term("categories", params.category), *term("uid", params.uid), *term("status", params.status)]
    filters += term("is_verified", params.is_verified)
    if params.query:
        filters.append(_like("title", params.query))
    if params.date_from is not None or params.date_to is not None:
        bounds = {"gte": params.date_from, "lte": params.date_to}
        filters.append({"range": {"date_start": {k: v.isoformat() for k, v in bounds.items() if v is not None}}})
    if params.min_confidence is not None:
        filters.append({"range": {"confidence": {"gte": params.min_confidence}}})
    if params.participant_entity_ids or params.participant_names:
        who = [*terms("search.participants.entity_id", params.participant_entity_ids or [])]
        for name in params.participant_names or []:
            who += [_like(f"search.participants.{f}", name) for f in ("raw_name", "raw_email", "entity_name")]
        filters.append(_nested("search.participants", bool_query(should=who, minimum_should_match=1)))
    if params.location_ids or params.place_names:
        where = [*terms("search.places.location_id", params.location_ids or [])]
        for name in params.place_names or []:
            where += [_like(f"search.places.{f}", name) for f in ("raw_text", "location_name")]
        filters.append(_nested("search.places", bool_query(should=where, minimum_should_match=1)))
    return filters


_SORT = {
    EventSortField.DATE_START: "date_start",
    EventSortField.DATE_CREATED: "date_created",
    EventSortField.DATE_UPDATED: "date_updated",
    EventSortField.TITLE: "search.title_lower",
    EventSortField.EVENT_TYPE: "search.event_type_name",
    EventSortField.STATUS: "search.status_name",
}


class ElasticsearchEventRepository(EventRepository):
    """Event reads over the `cipher-events` index."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = EVENTS.alias

    async def _source(self, event_id: str) -> dict | None:
        return await get_source(self.client, self.index, event_id, excludes=["search.participants", "search.places"])

    @override
    async def get_event(self, event_id: str) -> Event | None:
        source = await self._source(event_id)
        return from_source(source, Event) if source else None

    @override
    async def get_event_with_links(self, event_id: str) -> EventWithLinks | None:
        source = await self._source(event_id)
        if source is None:
            return None
        return EventWithLinks(
            **from_source(source, Event).model_dump(by_alias=False, exclude={"category"}),
            participants=[EventParticipant.model_validate(p) for p in source["search"]["participant_rows"]],
            places=[EventPlace.model_validate(p) for p in source["search"]["place_rows"]],
        )

    @override
    async def list_participants(self, event_id: str) -> list[EventParticipant]:
        source = await self._source(event_id)
        return [EventParticipant.model_validate(p) for p in source["search"]["participant_rows"]] if source else []

    @override
    async def list_places(self, event_id: str) -> list[EventPlace]:
        source = await self._source(event_id)
        return [EventPlace.model_validate(p) for p in source["search"]["place_rows"]] if source else []

    @override
    async def list_events(self, params: EventSearchParameters) -> PaginatedEventsResponse:
        direction = "desc" if params.sort_order == SortOrder.DESC else "asc"
        found = await search_page(
            self.client,
            self.index,
            query=bool_query(filters=_filters(params)),
            sort=[
                {_SORT[params.sort_by]: {"order": direction, "missing": "_first" if direction == "desc" else "_last"}},
                {"date_start": "asc"},
                {"id": "asc"},
            ],
            page=params.page,
            limit=params.limit,
        )
        return PaginatedEventsResponse(
            total=found.total,
            page=params.page,
            limit=params.limit,
            data=[from_source(source, Event) for source in found.sources],
        )

    @override
    async def calendar_events(self, params: EventSearchParameters) -> list[Event]:
        found = await search_page(
            self.client,
            self.index,
            query=bool_query(filters=_filters(params)),
            sort=[{"date_start": "asc"}, {"id": "asc"}],
            limit=2000,
        )
        return [from_source(source, Event) for source in found.sources]

    @override
    async def month_counts(self, *, dataset_ids: list[str] | None = None) -> list[EventMonthCount]:
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=_scope(dataset_ids)),
            size=0,
            aggs={"months": {"terms": {"field": "search.month", "size": _BUCKETS, "order": {"_key": "asc"}}}},
        )
        return [
            EventMonthCount(month=b["key"], count=b["doc_count"]) for b in response["aggregations"]["months"]["buckets"]
        ]

    async def _values(
        self, column: str, *, dataset_ids: list[str] | None, q: str | None, order: list | dict
    ) -> list[dict]:
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=_scope(dataset_ids)),
            size=0,
            aggs={
                "values": {
                    "terms": {
                        "field": column,
                        "size": _BUCKETS,
                        "order": order,
                        **({"include": _include_containing(q)} if q else {}),
                    }
                }
            },
        )
        return response["aggregations"]["values"]["buckets"]

    @override
    async def list_category_values(
        self, *, dataset_ids: list[str] | None = None, q: str | None = None, limit: int = 50
    ) -> list[str]:
        buckets = await self._values("categories", dataset_ids=dataset_ids, q=q, order={"_key": "asc"})
        return [b["key"] for b in buckets][:limit]

    @override
    async def list_tag_values(
        self, *, dataset_ids: list[str] | None = None, q: str | None = None, limit: int = 50
    ) -> list[str]:
        buckets = await self._values("tags", dataset_ids=dataset_ids, q=q, order=[{"_count": "desc"}, {"_key": "asc"}])
        return [b["key"] for b in buckets][:limit]

    async def _linked_and_unresolved(
        self,
        *,
        path: str,
        linked_field: str,
        linked_name: str,
        raw_field: str,
        dataset_ids: list[str] | None,
        q: str | None,
    ) -> tuple[list[tuple[str, int]], list[tuple[str, int]]]:
        """(linked id, event count) and (most common spelling, event count) for one nested link type."""
        linked = [{"exists": {"field": f"{path}.{linked_field}"}}, *([_like(f"{path}.{linked_name}", q)] if q else [])]
        unresolved = [
            bool_query(must_not=[{"exists": {"field": f"{path}.{linked_field}"}}]),
            {"exists": {"field": f"{path}.{raw_field}"}},
            *([_like(f"{path}.{raw_field}", q)] if q else []),
        ]
        events = {"events": {"reverse_nested": {}}}
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=_scope(dataset_ids)),
            size=0,
            aggs={
                "links": {
                    "nested": {"path": path},
                    "aggs": {
                        "linked": {
                            "filter": bool_query(filters=linked),
                            "aggs": {
                                "ids": {"terms": {"field": f"{path}.{linked_field}", "size": _BUCKETS}, "aggs": events}
                            },
                        },
                        "unresolved": {
                            "filter": bool_query(filters=unresolved),
                            "aggs": {
                                "keys": {
                                    "terms": {"field": f"{path}.raw_key", "size": _BUCKETS},
                                    "aggs": {
                                        **events,
                                        "spelling": {
                                            "terms": {
                                                "field": f"{path}.{raw_field}",
                                                "size": 1,
                                                "order": [{"_count": "desc"}, {"_key": "asc"}],
                                            }
                                        },
                                    },
                                }
                            },
                        },
                    },
                }
            },
        )
        links = response["aggregations"]["links"]
        linked_counts = [(b["key"], b["events"]["doc_count"]) for b in links["linked"]["ids"]["buckets"]]
        unresolved_counts = [
            (b["key"], b["spelling"]["buckets"][0]["key"], b["events"]["doc_count"])
            for b in links["unresolved"]["keys"]["buckets"]
        ]
        linked_counts.sort(key=lambda pair: (-pair[1], pair[0]))
        unresolved_counts.sort(key=lambda row: (-row[2], row[0].encode()))
        return linked_counts, [(spelling, count) for _, spelling, count in unresolved_counts]

    @override
    async def list_participant_options(
        self, *, dataset_ids: list[str] | None = None, q: str | None = None, limit: int = 50
    ) -> list[EventParticipantOption]:
        linked, unresolved = await self._linked_and_unresolved(
            path="search.participants",
            linked_field="entity_id",
            linked_name="entity_name",
            raw_field="raw",
            dataset_ids=dataset_ids,
            q=q,
        )
        response = await self.client.mget(
            index=ENTITIES.alias,
            ids=[entity_id for entity_id, _ in linked] or ["-"],
            source_includes=["person_id", "display_name", "entity_type", "search.is_canonical"],
        )
        entities = {doc["_id"]: doc["_source"] for doc in response["docs"] if doc.get("found")}
        options = [
            EventParticipantOption(
                entity_id=entity_id,
                person_id=entities[entity_id].get("person_id"),
                name=entities[entity_id]["display_name"],
                entity_type=EntityType(entities[entity_id]["entity_type"]),
                is_provisional=not entities[entity_id]["search"]["is_canonical"],
                event_count=count,
            )
            for entity_id, count in linked
            if entity_id in entities
        ][:limit]
        options += [EventParticipantOption(name=name, event_count=count) for name, count in unresolved[:limit]]
        return ranked_options(options, limit)

    @override
    async def list_place_options(
        self, *, dataset_ids: list[str] | None = None, q: str | None = None, limit: int = 50
    ) -> list[EventPlaceOption]:
        linked, unresolved = await self._linked_and_unresolved(
            path="search.places",
            linked_field="location_id",
            linked_name="location_label",
            raw_field="raw_text",
            dataset_ids=dataset_ids,
            q=q,
        )
        labels = await self._location_labels([location_id for location_id, _ in linked])
        options = [
            EventPlaceOption(location_id=location_id, name=labels[location_id], event_count=count)
            for location_id, count in linked
            if labels.get(location_id)
        ][:limit]
        options += [EventPlaceOption(name=name, event_count=count) for name, count in unresolved[:limit]]
        return ranked_options(options, limit)

    async def _location_labels(self, location_ids: list[str]) -> dict[str, str]:
        """Each linked location's label (name, else address, else city), as stored on the events."""
        if not location_ids:
            return {}
        response = await self.client.search(
            index=self.index,
            size=0,
            aggs={
                "places": {
                    "nested": {"path": "search.places"},
                    "aggs": {
                        "ids": {
                            "terms": {
                                "field": "search.places.location_id",
                                "include": location_ids,
                                "size": len(location_ids),
                            },
                            "aggs": {"label": {"terms": {"field": "search.places.location_label", "size": 1}}},
                        }
                    },
                }
            },
        )
        return {
            b["key"]: b["label"]["buckets"][0]["key"]
            for b in response["aggregations"]["places"]["ids"]["buckets"]
            if b["label"]["buckets"]
        }


def _include_containing(q: str) -> str:
    """A case-insensitive terms-aggregation `include` regex for values containing `q` (Postgres ILIKE)."""
    return ".*" + "".join(_regex_char(char) for char in q) + ".*"


def _regex_char(char: str) -> str:
    if char.lower() != char.upper():
        return f"[{char.lower()}{char.upper()}]"
    return "\\" + char if char in '.?+*|{}[]()"\\#@&<>~' else char
