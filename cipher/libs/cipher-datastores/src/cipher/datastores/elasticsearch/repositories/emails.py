"""Emails on Elasticsearch, one document per message, for counting who emails whom and when.

A message is identified as Postgres identifies it: meaningful hash, else Message-ID, else the file's
sha256, so copies in several mailboxes are one document and document counts are distinct messages.
`search` holds the copies' datasets and dates (ISO strings, compared as Postgres compares them), the
periods they fall in, and one nested row per header slot: its role, the entities mentioned there, and
the party it counts for (the named person or organization, else the address's owner, else the address).
"""

import re
from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.elasticsearch.read_model import KEYWORD, IndexSpec, bool_query, mget_sources, terms
from cipher.datastores.elasticsearch.sync import Projection
from cipher.schemas.content.email import EmailCountBucket, EmailCountGroupBy, EmailCountRequest, EmailCounts
from elasticsearch import AsyncElasticsearch

_PERIOD_FIELD = {EmailCountGroupBy.YEAR: "year", EmailCountGroupBy.MONTH: "month", EmailCountGroupBy.DAY: "day"}
_MAX_PERIODS = 1000
_SENDER = re.compile(r"^header\.(from|sender)")
_RECIPIENT = re.compile(r"^header\.(to|cc|bcc)\[")
_PARTY_ROLE = {
    EmailCountGroupBy.SENDER: "sender",
    EmailCountGroupBy.RECIPIENT: "recipient",
    EmailCountGroupBy.CORRESPONDENT: "participant",
}

EMAILS = IndexSpec(
    name="emails",
    properties={
        "search": {
            "properties": {
                "dataset_ids": KEYWORD,
                "dates": KEYWORD,
                "copies": {
                    "type": "nested",
                    "properties": {"date": KEYWORD, "year": KEYWORD, "month": KEYWORD, "day": KEYWORD},
                },
                "slots": {
                    "type": "nested",
                    "properties": {
                        "sender": {"type": "boolean"},
                        "recipient": {"type": "boolean"},
                        "entity_ids": KEYWORD,
                        "party_id": KEYWORD,
                        "address_id": KEYWORD,
                    },
                },
            }
        }
    },
)

_MESSAGE_KEY = "coalesce(et.metadata->>'meaningful_hash', et.metadata->>'message_id', f.sha256)"
_EMAILS = f"""
SELECT f.id AS file_id, f.dataset_id, {_MESSAGE_KEY} AS message_key,
       coalesce(et.metadata->>'date_sent', et.metadata->>'date_content_created') AS date_sent
FROM file f JOIN extracted_text et ON et.file_id = f.id
WHERE f.filetype_group = 'email' AND {_MESSAGE_KEY} = ANY(:keys) AND (
    (et.metadata ? 'meaningful_hash' AND et.metadata->>'meaningful_hash' = ANY(:keys))
    OR (et.metadata ? 'message_id' AND et.metadata->>'message_id' = ANY(:keys))
    OR f.sha256 = ANY(:keys))
"""
_SLOTS = """
SELECT m.file_id, m.field_path,
       max(m.entity_id) FILTER (WHERE m.selector_type IS NULL) AS named_id,
       max(m.entity_id) FILTER (WHERE m.selector_type IS NOT NULL) AS address_id,
       array_agg(DISTINCT m.entity_id) AS entity_ids
FROM mention m
WHERE m.file_id = ANY(:files) AND m.field_path LIKE 'header.%' AND m.entity_id IS NOT NULL
GROUP BY 1, 2
"""
_OWNERS = """
SELECT DISTINCT ON (r.dst_entity_id) r.dst_entity_id, r.src_entity_id FROM entity_relationship r
WHERE r.dst_entity_id = ANY(:ids) AND r.relationship_type = 'HAS_SELECTOR'
ORDER BY r.dst_entity_id, r.src_entity_id
"""


async def _build(session: AsyncSession, keys: list[str]) -> list[tuple[str, dict]]:
    messages: dict[str, list] = {}
    for row in (await session.execute(text(_EMAILS), {"keys": keys})).mappings():
        messages.setdefault(row["message_key"], []).append(row)
    files = [row["file_id"] for copies in messages.values() for row in copies]
    slots: dict[str, list] = {}
    for row in (await session.execute(text(_SLOTS), {"files": files})).mappings():
        slots.setdefault(row["file_id"], []).append(row)
    addresses = sorted({s["address_id"] for rows in slots.values() for s in rows if s["address_id"]})
    owners = dict((await session.execute(text(_OWNERS), {"ids": addresses})).tuples().all())
    docs = []
    for key, copies in messages.items():
        dates = sorted({c["date_sent"] for c in copies if c["date_sent"]})
        rows = [s for c in copies for s in slots.get(c["file_id"], [])]
        docs.append(
            (
                key,
                {
                    "message_key": key,
                    "file_ids": sorted(c["file_id"] for c in copies),
                    "search": {
                        "dataset_ids": sorted({c["dataset_id"] for c in copies}),
                        "dates": dates,
                        "copies": [
                            {"date": d, **{name: d[:length] for name, length in _NAMED_PERIODS.items()}}
                            for d in (c["date_sent"] for c in copies)
                            if d
                        ],
                        "slots": [
                            {
                                "sender": bool(_SENDER.match(s["field_path"])),
                                "recipient": bool(_RECIPIENT.match(s["field_path"])),
                                "entity_ids": s["entity_ids"],
                                "party_id": s["named_id"] or owners.get(s["address_id"]) or s["address_id"],
                                "address_id": s["address_id"],
                            }
                            for s in rows
                        ],
                    },
                },
            )
        )
    return docs


_NAMED_PERIODS = {"year": 4, "month": 7, "day": 10}
_KEYS_OF = f"SELECT DISTINCT {_MESSAGE_KEY} FROM file f JOIN extracted_text et ON et.file_id = f.id WHERE f.filetype_group = 'email'"

EMAIL_PROJECTION = Projection(
    spec=EMAILS,
    repository="mention",
    build=_build,
    all_ids_sql=_KEYS_OF,
    dataset_ids_sql=_KEYS_OF + " AND f.dataset_id = :dataset_id",
    changed_sql=(
        _KEYS_OF + " AND (f.date_updated > :since OR et.date_last_updated > :since)",
        _KEYS_OF
        + " AND f.id IN (SELECT file_id FROM mention WHERE field_path LIKE 'header.%' AND date_updated > :since)",
        _KEYS_OF + " AND f.id IN (SELECT m.file_id FROM mention m JOIN entity e ON e.id = m.entity_id "
        "WHERE m.field_path LIKE 'header.%' AND e.entity_type = 'SELECTOR' AND e.date_updated > :since)",
        _KEYS_OF
        + " AND f.id IN (SELECT m.file_id FROM mention m JOIN entity_relationship r ON r.dst_entity_id = m.entity_id "
        "WHERE m.field_path LIKE 'header.%' AND r.relationship_type = 'HAS_SELECTOR' AND r.date_updated > :since)",
    ),
    tables=frozenset({"file", "extracted_text", "mention", "entity", "entity_relationship"}),
)


def _date_range(request: EmailCountRequest) -> dict | None:
    """Copies sent in the requested days (dates compared as strings, as Postgres compares them)."""
    bounds = {}
    if request.date_from:
        bounds["gte"] = request.date_from.isoformat()
    if request.date_to:
        bounds["lt"] = (request.date_to + timedelta(days=1)).isoformat()
    return {"range": {"search.copies.date": bounds}} if bounds else None


def _nested_slots(query: dict) -> dict:
    return {"nested": {"path": "search.slots", "query": query}}


async def _identity(client: AsyncElasticsearch, entity_id: str) -> list[str]:
    """An entity plus the selectors it `has_selector` (an address filter counts the address's emails)."""
    from cipher.datastores.elasticsearch.repositories.graph import RELATIONSHIPS

    response = await client.search(
        index=RELATIONSHIPS.alias,
        query=bool_query(
            filters=[{"term": {"relationship_type": "has_selector"}}, {"term": {"src_entity_id": entity_id}}]
        ),
        size=10_000,
        source_includes=["dst_entity_id"],
    )
    return [entity_id, *(hit["_source"]["dst_entity_id"] for hit in response["hits"]["hits"])]


async def _owners(client: AsyncElasticsearch, ids: list[str]) -> list[str]:
    from cipher.datastores.elasticsearch.repositories.graph import RELATIONSHIPS

    response = await client.search(
        index=RELATIONSHIPS.alias,
        query=bool_query(filters=[{"term": {"relationship_type": "has_selector"}}, *terms("dst_entity_id", ids)]),
        size=10_000,
        source_includes=["src_entity_id"],
    )
    return [hit["_source"]["src_entity_id"] for hit in response["hits"]["hits"]]


def _role(role: str) -> list[dict]:
    return [] if role == "participant" else [{"term": {f"search.slots.{role}": True}}]


async def _filters(client: AsyncElasticsearch, request: EmailCountRequest) -> tuple[list[dict], list[str]]:
    """The request's filters, and the filtered parties (with their selectors) that party buckets leave out."""
    filters = [*terms("search.dataset_ids", request.dataset_ids)]
    if request.dataset_id:
        filters.append({"term": {"search.dataset_ids": request.dataset_id}})
    seeds: list[str] = []
    for role, entity_ids in (
        ("sender", request.sent_from),
        ("recipient", request.sent_to),
        ("participant", request.participants),
    ):
        identities = [await _identity(client, entity_id) for entity_id in entity_ids or []]
        seeds += [i for identity in identities for i in identity]
        groups = [[i for identity in identities for i in identity]] if role != "participant" else identities
        for group in groups:
            if group:
                filters.append(
                    _nested_slots(bool_query(filters=[*_role(role), *terms("search.slots.entity_ids", group)]))
                )
    if within := _date_range(request):
        filters.append({"nested": {"path": "search.copies", "query": within}})
    seeds += await _owners(client, seeds) if seeds else []
    return filters, sorted(set(seeds))


_FIRST_LAST = {
    "first": {
        "top_hits": {
            "size": 1,
            "sort": [{"search.dates": {"order": "asc", "mode": "min"}}],
            "_source": ["search.dates"],
        }
    },
    "last": {
        "top_hits": {
            "size": 1,
            "sort": [{"search.dates": {"order": "desc", "mode": "max"}}],
            "_source": ["search.dates"],
        }
    },
}


def _dates(bucket: dict, *, within: str | None = None) -> dict:
    """First and last date of a bucket's emails (within a period, when given)."""

    def pick(name: str, choose) -> str | None:  # noqa: ANN001
        hits = bucket[name]["hits"]["hits"]
        dates = (
            [d for d in hits[0]["_source"]["search"]["dates"] if within is None or d.startswith(within)] if hits else []
        )
        return choose(dates) if dates else None

    return {"date_first": pick("first", min), "date_last": pick("last", max)}


async def count_emails(client: AsyncElasticsearch, request: EmailCountRequest) -> EmailCounts:
    """`MentionRepository.count_emails` over `cipher-emails`."""
    from cipher.datastores.elasticsearch.repositories.entity import ENTITIES

    filters, seeds = await _filters(client, request)
    query = bool_query(filters=filters)
    total = (await client.count(index=EMAILS.alias, query=query))["count"]
    if request.group_by in _PERIOD_FIELD:
        field_name = _PERIOD_FIELD[request.group_by]
        within = _date_range(request)
        response = await client.search(
            index=EMAILS.alias,
            query=query,
            size=0,
            aggs={
                "copies": {
                    "nested": {"path": "search.copies"},
                    "aggs": {
                        "dated": {
                            "filter": within or {"match_all": {}},
                            "aggs": {
                                "periods": {
                                    "terms": {
                                        "field": f"search.copies.{field_name}",
                                        "size": _MAX_PERIODS,
                                        "order": {"_key": "asc"},
                                    },
                                    "aggs": {
                                        "messages": {"reverse_nested": {}},
                                        "first": {
                                            "terms": {
                                                "field": "search.copies.date",
                                                "size": 1,
                                                "order": {"_key": "asc"},
                                            }
                                        },
                                        "last": {
                                            "terms": {
                                                "field": "search.copies.date",
                                                "size": 1,
                                                "order": {"_key": "desc"},
                                            }
                                        },
                                    },
                                }
                            },
                        }
                    },
                }
            },
        )
        buckets = [
            EmailCountBucket(
                key=b["key"],
                label=b["key"],
                email_count=b["messages"]["doc_count"],
                date_first=b["first"]["buckets"][0]["key"],
                date_last=b["last"]["buckets"][0]["key"],
            )
            for b in response["aggregations"]["copies"]["dated"]["periods"]["buckets"]
        ]
        return EmailCounts(total_emails=total, group_by=request.group_by, buckets=buckets)
    role = _PARTY_ROLE[request.group_by]
    slot_filter = bool_query(
        filters=_role(role),
        must_not=[*terms("search.slots.party_id", seeds or None), *terms("search.slots.address_id", seeds or None)],
    )
    response = await client.search(
        index=EMAILS.alias,
        query=query,
        size=0,
        aggs={
            "slots": {
                "nested": {"path": "search.slots"},
                "aggs": {
                    "role": {
                        "filter": slot_filter,
                        "aggs": {
                            "parties": {
                                "terms": {"field": "search.slots.party_id", "size": 65_536},
                                "aggs": {
                                    "addresses": {"terms": {"field": "search.slots.address_id", "size": 1000}},
                                    "emails": {"reverse_nested": {}, "aggs": _FIRST_LAST},
                                },
                            }
                        },
                    }
                },
            }
        },
    )
    parties = response["aggregations"]["slots"]["role"]["parties"]["buckets"]
    names = await mget_sources(
        client,
        ENTITIES.alias,
        [b["key"] for b in parties] + [a["key"] for b in parties for a in b["addresses"]["buckets"]],
    )
    rows = []
    for b in parties:
        entity = names.get(b["key"])
        if entity is None:
            continue
        addresses = sorted(
            {names[a["key"]]["display_name"] for a in b["addresses"]["buckets"] if a["key"] in names}, key=str.encode
        )
        rows.append(
            EmailCountBucket(
                key=b["key"],
                label=entity["display_name"],
                entity_type=entity["entity_type"],
                addresses=addresses,
                email_count=b["emails"]["doc_count"],
                **_dates(b["emails"]),
            )
        )
    rows.sort(key=lambda bucket: (-bucket.email_count, bucket.label.encode(), bucket.key))
    return EmailCounts(total_emails=total, group_by=request.group_by, buckets=rows[: request.limit])
