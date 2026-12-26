"""Mention relationships on Elasticsearch: relationships between two mentions, edge evidence and email signatures.

`cipher-mention-relationships` holds each `MentionRelationship` with both of its mentions under
`search`; resolved twins and snippets are read from `cipher-mentions` and `cipher-texts` at query
time, as Postgres joins them. `cipher-email-signatures` holds one row per email whose signature was
read: its relationship and pending counts, the person and organizations it names, and the email's
subject, sender and date.
"""

from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.mention_relationship import (
    SIGNATURE_EXTRACTOR,
    SIGNATURE_REVIEW_EXTRACTORS,
    MentionRelationshipRepository,
    email_evidence,
    email_fields,
    needs_twin,
    relationship_evidence,
    signature_bounds,
    twin_entities,
    twin_preference,
    with_twin,
)
from cipher.datastores.elasticsearch.indices import EMAIL_SIGNATURES, FILES, MENTION_RELATIONSHIPS, MENTIONS, TEXTS
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    get_source,
    mget_sources,
    search_page,
    terms,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.registry import planned
from cipher.schemas.graph.mention import Mention, MentionedType
from cipher.schemas.graph.mention_relationship import (
    EmailSignature,
    EmailSignatureSearchParameters,
    EmailSignatureSummary,
    MentionRelationship,
    MentionRelationshipDraft,
    MentionRelationshipUpdate,
    MentionRelationshipView,
    PaginatedEmailSignaturesResponse,
    RelationshipEvidence,
)
from cipher.schemas.graph.ontology import RelationshipType
from elasticsearch import AsyncElasticsearch

_SCAN = 10_000


# The copy a relation is shown through: its own file, or its text's earliest copy.
_COPIES = """
SELECT r.id, c.id AS file_id, c.dataset_id FROM mention_relationship r
CROSS JOIN LATERAL (
    SELECT f.id, f.dataset_id FROM file f
    WHERE f.id = r.file_id OR (r.file_id IS NULL AND f.text_id = r.text_id)
    ORDER BY f.date_created, f.id LIMIT 1
) c
WHERE r.id = ANY(:ids)
"""


async def _build_relationships(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    relations = [
        MentionRelationship.model_validate(dict(row))
        for row in (
            await session.execute(text("SELECT * FROM mention_relationship WHERE id = ANY(:ids)"), {"ids": ids})
        ).mappings()
    ]
    ends = {r.src_mention_id for r in relations} | {r.dst_mention_id for r in relations}
    mentions = {
        row["id"]: Mention.model_validate(dict(row))
        for row in (
            await session.execute(text("SELECT * FROM mention WHERE id = ANY(:ids)"), {"ids": list(ends)})
        ).mappings()
    }
    copies = {row.id: row for row in (await session.execute(text(_COPIES), {"ids": ids})).all()}
    docs = []
    for relation in relations:
        src, dst = mentions.get(relation.src_mention_id), mentions.get(relation.dst_mention_id)
        copy = copies.get(relation.id)
        if src is None or dst is None:
            continue
        docs.append(
            (
                relation.id,
                document(
                    relation,
                    src=src.model_dump(mode="json"),
                    dst=dst.model_dump(mode="json"),
                    src_entity_id=src.entity_id,
                    dst_entity_id=dst.entity_id,
                    src_file_id=src.file_id,
                    src_entity_type=src.entity_type,
                    copy_file_id=copy.file_id if copy else None,
                    copy_dataset_id=copy.dataset_id if copy else None,
                ),
            )
        )
    return docs


MENTION_RELATIONSHIP_PROJECTION = Projection(
    spec=MENTION_RELATIONSHIPS,
    repository="mention_relationship",
    build=_build_relationships,
    all_ids_sql="SELECT id FROM mention_relationship",
    dataset_ids_sql="SELECT id FROM mention_relationship WHERE dataset_ids @> ARRAY[CAST(:dataset_id AS text)]",
    changed_sql=(
        "SELECT id FROM mention_relationship WHERE date_updated > :since",
        "SELECT r.id FROM mention_relationship r JOIN mention m ON m.id = r.src_mention_id WHERE m.date_updated > :since "
        "UNION SELECT r.id FROM mention_relationship r JOIN mention m ON m.id = r.dst_mention_id "
        "WHERE m.date_updated > :since",
    ),
    tables=frozenset({"mention_relationship", "mention"}),
)


_SIGNATURE_ROWS = """
SELECT mr.file_id, f.dataset_id, count(*) AS relationship_count,
       count(*) FILTER (WHERE mr.date_reviewed IS NULL) AS pending_count,
       f.metadata, (f.metadata->>'date_sent')::timestamptz AS date_sent,
       (SELECT m.surface_text FROM mention m WHERE m.file_id = mr.file_id AND m.extractor = :signature
          AND m.field_path = 'signature.person' AND m.entity_type = 'PERSON' ORDER BY m.id LIMIT 1) AS person_name,
       (SELECT array_agg(m.surface_text ORDER BY m.field_path COLLATE "C", m.id) FROM mention m
         WHERE m.file_id = mr.file_id AND m.extractor = :signature AND m.field_path LIKE 'signature.unit.%'
           AND m.entity_type = 'ORGANIZATION') AS organizations
FROM mention_relationship mr JOIN file f ON f.id = mr.file_id
WHERE mr.file_id = ANY(:ids) AND mr.extractor = ANY(CAST(:extractors AS text[]))
GROUP BY mr.file_id, f.dataset_id, f.metadata
HAVING bool_or(mr.extractor = :signature)
"""


async def _build_signatures(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    params = {"ids": ids, "extractors": list(SIGNATURE_REVIEW_EXTRACTORS), "signature": SIGNATURE_EXTRACTOR}
    docs = []
    for row in (await session.execute(text(_SIGNATURE_ROWS), params)).mappings():
        metadata = row["metadata"] or {}
        sender = metadata.get("sent_from") or {}
        searchable = [row["person_name"], " ".join(row["organizations"] or [])]
        searchable += [metadata.get("title"), sender.get("name"), sender.get("value")]
        summary = EmailSignatureSummary(
            file_id=row["file_id"],
            dataset_id=row["dataset_id"],
            person_name=row["person_name"],
            organizations=row["organizations"] or [],
            relationship_count=row["relationship_count"],
            pending_count=row["pending_count"],
            **email_fields(row["metadata"]),
        )
        docs.append(
            (
                row["file_id"],
                {
                    "file_id": row["file_id"],
                    "dataset_id": row["dataset_id"],
                    "pending_count": row["pending_count"],
                    "search": {
                        "text": " ".join(part for part in searchable if part is not None),
                        "date_sent": row["date_sent"].isoformat() if row["date_sent"] else None,
                        "summary": summary.model_dump(mode="json"),
                    },
                },
            )
        )
    return docs


EMAIL_SIGNATURE_PROJECTION = Projection(
    spec=EMAIL_SIGNATURES,
    repository="mention_relationship",
    build=_build_signatures,
    all_ids_sql=f"SELECT DISTINCT file_id FROM mention_relationship WHERE extractor = '{SIGNATURE_EXTRACTOR}'",
    dataset_ids_sql="SELECT DISTINCT r.file_id FROM mention_relationship r JOIN file f ON f.id = r.file_id "
    "WHERE f.dataset_id = :dataset_id",
    changed_sql=(
        "SELECT DISTINCT file_id FROM mention_relationship WHERE date_updated > :since",
        f"SELECT DISTINCT file_id FROM mention WHERE extractor = '{SIGNATURE_EXTRACTOR}' AND date_updated > :since",
        "SELECT id FROM file WHERE date_updated > :since AND id IN (SELECT file_id FROM mention_relationship)",
    ),
    tables=frozenset({"mention_relationship", "mention", "file"}),
)


def _wildcard_contains(value: str) -> str:
    return "*" + value.replace("\\", "\\\\").replace("*", "\\*").replace("?", "\\?") + "*"


class ElasticsearchMentionRelationshipRepository(MentionRelationshipRepository):
    """Mention-relationship reads over `cipher-mention-relationships` and `cipher-email-signatures`."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = MENTION_RELATIONSHIPS.alias

    async def _relations(self, *, query: dict, sort: list, limit: int = _SCAN) -> list[dict]:
        response = await self.client.search(index=self.index, query=query, sort=sort, size=limit)
        return [hit["_source"] for hit in response["hits"]["hits"]]

    async def _texts_by_id(self, text_ids: list[str]) -> dict[str, dict]:
        if not text_ids:
            return {}
        response = await self.client.search(
            index=TEXTS.alias,
            query=bool_query(filters=terms("id", text_ids)),
            size=len(text_ids),
            source_includes=["id", "content", "metadata", "file_id"],
        )
        return {hit["_source"]["id"]: hit["_source"] for hit in response["hits"]["hits"]}

    async def _resolved_twins(self, mentions: list[Mention]) -> dict[str, str]:
        pending = [m for m in mentions if needs_twin(m)]
        if not pending:
            return {}
        response = await self.client.search(
            index=MENTIONS.alias,
            query=bool_query(
                filters=[
                    *terms("mentioned_id", sorted({m.mentioned_id for m in pending})),
                    *terms("normalized_value", sorted({m.normalized_value for m in pending if m.normalized_value})),
                    {"exists": {"field": "entity_id"}},
                ]
            ),
            size=_SCAN,
            source_excludes=["search"],
        )
        resolved = sorted(
            (from_source(hit["_source"], Mention) for hit in response["hits"]["hits"]), key=twin_preference
        )
        return twin_entities(pending, resolved)

    async def _views(self, query: dict) -> list[MentionRelationshipView]:
        sources = await self._relations(query=query, sort=[{"date_created": "asc"}, {"id": "asc"}])
        pairs = [
            (
                from_source(source, MentionRelationship),
                Mention.model_validate(source["search"]["src"]),
                Mention.model_validate(source["search"]["dst"]),
            )
            for source in sources
        ]
        twins = await self._resolved_twins([m for _, src, dst in pairs for m in (src, dst)])
        return [
            MentionRelationshipView(**relation.model_dump(), src=with_twin(src, twins), dst=with_twin(dst, twins))
            for relation, src, dst in pairs
        ]

    @override
    async def list_for_file(self, file_id: str) -> list[MentionRelationshipView]:

        file = await get_source(self.client, FILES.alias, file_id)
        text_id = file.get("text_id") if file else None
        return await self._views(
            bool_query(
                should=[
                    {"term": {"file_id": file_id}},
                    {"term": {"search.src_file_id": file_id}},
                    *([{"term": {"text_id": text_id}}] if text_id else []),
                ],
                minimum_should_match=1,
            )
        )

    @override
    async def get_view(self, relation_id: str) -> MentionRelationshipView | None:
        views = await self._views({"term": {"id": relation_id}})
        return views[0] if views else None

    @override
    async def evidence_for(
        self,
        *,
        src_entity_id: str | None = None,
        dst_entity_id: str | None = None,
        relationship_type: RelationshipType | None = None,
        mention_relationship_ids: list[str] | None = None,
        dataset_ids: list[str] | None = None,
        limit: int = 25,
    ) -> list[RelationshipEvidence]:
        if mention_relationship_ids is not None:
            filters = terms("id", mention_relationship_ids)
        else:

            def pair(a: str | None, b: str | None) -> dict:
                ends = [
                    {"term": {"search.src_entity_id": a}}
                    if a
                    else {"bool": {"must_not": {"exists": {"field": "search.src_entity_id"}}}},
                    {"term": {"search.dst_entity_id": b}}
                    if b
                    else {"bool": {"must_not": {"exists": {"field": "search.dst_entity_id"}}}},
                ]
                return bool_query(filters=ends)

            filters = [
                {"term": {"relationship_type": RelationshipType(relationship_type).value}},
                bool_query(
                    should=[pair(src_entity_id, dst_entity_id), pair(dst_entity_id, src_entity_id)],
                    minimum_should_match=1,
                ),
            ]
        sources = await self._relations(
            query=bool_query(filters=[*filters, *terms("dataset_ids", dataset_ids)]),
            sort=[{"confidence": "desc"}, {"date_created": "asc"}, {"id": "asc"}],
            limit=limit,
        )
        # shown through a copy in scope: the earliest one (in the index) when it is, else any in `dataset_ids`
        copies = await mget_sources(
            self.client, TEXTS.alias, sorted({c for s in sources if (c := s["search"].get("copy_file_id"))})
        )
        evidence = []
        for source in sources:
            relation = from_source(source, MentionRelationship)
            src, dst = Mention.model_validate(source["search"]["src"]), Mention.model_validate(source["search"]["dst"])
            copy_id = source["search"].get("copy_file_id")
            copy = copies.get(copy_id or "")
            if copy and dataset_ids is not None and source["search"].get("copy_dataset_id") not in dataset_ids:
                copy_id, copy = await self._copy_in(text_id=relation.text_id, dataset_ids=dataset_ids)
            content = copy["content"] if copy and src.mentioned_type == MentionedType.EXTRACTED_TEXT else None
            evidence.append(
                relationship_evidence(
                    relation,
                    src,
                    dst,
                    content,
                    copy["metadata"] if copy else None,
                    file_id=copy_id,
                    dataset_id=source["search"].get("copy_dataset_id") or relation.dataset_ids[0],
                )
            )
        return evidence

    async def _copy_in(self, *, text_id: str | None, dataset_ids: list[str]) -> tuple[str | None, dict | None]:
        """A copy of the text in one of these datasets (`TEXTS` is one document per copy)."""
        if text_id is None:
            return None, None
        response = await self.client.search(
            index=TEXTS.alias,
            query=bool_query(filters=[{"term": {"id": text_id}}, *terms("search.dataset_id", dataset_ids)]),
            sort=[{"file_id": "asc"}],
            size=1,
            source_includes=["file_id", "content", "metadata"],
        )
        hits = response["hits"]["hits"]
        return (hits[0]["_source"]["file_id"], hits[0]["_source"]) if hits else (None, None)

    @override
    async def emails_from(
        self, addresses: list[str], *, dataset_ids: list[str] | None = None, limit: int = 25
    ) -> list[RelationshipEvidence]:
        response = await self.client.search(
            index=TEXTS.alias,
            query=bool_query(
                filters=[
                    *terms("search.sender", [address.lower() for address in addresses]),
                    *terms("search.dataset_id", dataset_ids),
                ]
            ),
            sort=[{"search.date_sent": {"order": "desc", "missing": "_last"}}, {"file_id": "asc"}],
            size=limit,
            source_includes=["file_id", "content", "metadata", "search.dataset_id"],
        )
        return [
            email_evidence(
                dataset_id=hit["_source"]["search"]["dataset_id"],
                file_id=hit["_source"]["file_id"],
                content=hit["_source"]["content"],
                metadata=hit["_source"]["metadata"],
            )
            for hit in response["hits"]["hits"]
        ]

    @override
    async def list_email_signatures(self, params: EmailSignatureSearchParameters) -> PaginatedEmailSignaturesResponse:
        filters = terms("dataset_id", params.dataset_ids)
        if params.is_pending is not None:
            pending = {"range": {"pending_count": {"gt": 0}}}
            filters.append(pending if params.is_pending else bool_query(must_not=[pending]))
        if query := (params.query or "").strip():
            filters.append(
                {"wildcard": {"search.text": {"value": _wildcard_contains(query), "case_insensitive": True}}}
            )
        found = await search_page(
            self.client,
            EMAIL_SIGNATURES.alias,
            query=bool_query(filters=filters),
            sort=[{"search.date_sent": {"order": "desc", "missing": "_last"}}, {"file_id": "asc"}],
            page=params.page,
            limit=params.limit,
            source_excludes=["search.text"],
        )
        return PaginatedEmailSignaturesResponse(
            total=found.total if found.sources else 0,
            page=params.page,
            limit=params.limit,
            data=[EmailSignatureSummary.model_validate(source["search"]["summary"]) for source in found.sources],
        )

    @override
    async def get_email_signature(self, file_id: str) -> EmailSignature | None:
        response = await self.client.search(
            index=MENTIONS.alias,
            query=bool_query(
                filters=[
                    {"term": {"file_id": file_id}},
                    {"term": {"extractor": SIGNATURE_EXTRACTOR}},
                    {"term": {"mentioned_type": MentionedType.EXTRACTED_TEXT.value}},
                    {"exists": {"field": "start_offset"}},
                ]
            ),
            size=0,
            aggs={
                "texts": {
                    "multi_terms": {
                        "terms": [{"field": "mentioned_id"}, {"field": "file_id"}],
                        "size": 1,
                        "order": {"_key": "asc"},
                    },
                    "aggs": {"start": {"min": {"field": "start_offset"}}, "end": {"max": {"field": "end_offset"}}},
                }
            },
        )
        buckets = response["aggregations"]["texts"]["buckets"]
        if not buckets:
            return None
        bucket = buckets[0]
        text_id, _ = bucket["key"]

        file = await get_source(self.client, FILES.alias, file_id)
        if file is None:
            return None
        dataset_id = file["dataset_id"]
        extracted = await get_source(self.client, TEXTS.alias, file_id)  # the copy: its own headers
        start, end = signature_bounds(
            extracted["content"] if extracted else "",
            start=int(bucket["start"]["value"]),
            end=int(bucket["end"]["value"]),
        )
        return EmailSignature(
            file_id=file_id,
            dataset_id=dataset_id,
            extracted_text_id=text_id,
            start_offset=start,
            end_offset=end,
            **email_fields(extracted["metadata"] if extracted else None),
        )

    @override
    @planned
    async def promote_to_candidates(self, dataset_id: str | None = None, *, entity_ids: list[str] | None = None) -> int:
        raise NotImplementedError

    @override
    @planned
    async def create_manual(self, draft: MentionRelationshipDraft) -> MentionRelationshipView:
        raise NotImplementedError

    @override
    @planned
    async def update_relation(
        self, relation_id: str, patch: MentionRelationshipUpdate
    ) -> MentionRelationshipView | None:
        raise NotImplementedError

    @override
    @planned
    async def accept(self, relation_id: str, *, reviewed_by: str | None) -> MentionRelationshipView | None:
        raise NotImplementedError

    @override
    @planned
    async def reject(self, relation_id: str, *, reviewed_by: str | None) -> MentionRelationshipView | None:
        raise NotImplementedError

    @override
    @planned
    async def reopen(self, relation_id: str) -> MentionRelationshipView | None:
        raise NotImplementedError

    @override
    @planned
    async def delete_manual(self, relation_id: str) -> bool:
        raise NotImplementedError
