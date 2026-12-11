"""Extracted text on Elasticsearch, one document per file: the text page and an email's copies and conversation.

Each document is the `ExtractedText` the Postgres repository returns (content stored, not indexed --
text search runs over chunks), plus `search`: the file's dataset and filetype group, and the email
fields conversations are found by (meaningful hash, conversation id, message key, subject, date sent).
"""

from datetime import datetime
from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.extracted_text import ExtractedTextRepository
from cipher.datastores.elasticsearch.read_model import (
    KEYWORD,
    NOT_INDEXED,
    IndexSpec,
    bool_query,
    document,
    from_source,
    get_source,
    terms,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.schemas.content.email import ConversationEmail, ConversationEmailText
from cipher.schemas.content.extraction import ExtractedText
from elasticsearch import AsyncElasticsearch

MAX_CONVERSATION_TEXT_CHARS = 20_000
MAX_CONVERSATION_EMAILS = 500
_SCAN = 10_000

TEXTS = IndexSpec(
    name="texts",
    properties={
        "content": {"type": "text", "index": False},
        "metadata": NOT_INDEXED,
        "corrected_ranges": NOT_INDEXED,
        "prechunked": NOT_INDEXED,
        "search": {
            "properties": {
                "dataset_id": KEYWORD,
                "filetype_group": KEYWORD,
                "meaningful_hash": KEYWORD,
                "conversation_id": KEYWORD,
                "message_key": KEYWORD,
                "title_lower": {"type": "keyword", "ignore_above": 8000},
                "sender": KEYWORD,
                "date_sent": {"type": "date_nanos"},
                "title": NOT_INDEXED,
                "from_name": NOT_INDEXED,
                "from_address": NOT_INDEXED,
            }
        },
    },
)

_ROWS = """
SELECT t.*, f.dataset_id AS file_dataset_id, f.filetype_group,
       t.metadata->>'meaningful_hash' AS meaningful_hash, t.metadata->>'conversation_id' AS conversation_id,
       coalesce(t.metadata->>'meaningful_hash', t.metadata->>'message_id', t.file_id) AS message_key,
       t.metadata->>'title' AS title, lower(t.metadata->>'title') AS title_lower,
       t.metadata->'sent_from'->>'name' AS from_name, t.metadata->'sent_from'->>'value' AS from_address,
       lower(t.metadata->'sent_from'->>'value') AS sender,
       (t.metadata->>'date_sent')::timestamptz AS date_sent
FROM extracted_text t JOIN file f ON f.id = t.file_id
WHERE t.file_id = ANY(:ids)
"""


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    docs = []
    for row in (await session.execute(text(_ROWS), {"ids": ids})).mappings():
        extracted = ExtractedText.model_validate(dict(row))
        date_sent = row["date_sent"]
        docs.append(
            (
                extracted.file_id,
                document(
                    extracted,
                    dataset_id=row["file_dataset_id"],
                    filetype_group=row["filetype_group"],
                    meaningful_hash=row["meaningful_hash"],
                    conversation_id=row["conversation_id"],
                    message_key=row["message_key"],
                    title_lower=row["title_lower"],
                    date_sent=date_sent.isoformat() if date_sent else None,
                    title=row["title"],
                    from_name=row["from_name"],
                    from_address=row["from_address"],
                    sender=row["sender"],
                ),
            )
        )
    return docs


TEXT_PROJECTION = Projection(
    spec=TEXTS,
    repository="extracted_text",
    build=_build,
    all_ids_sql="SELECT file_id FROM extracted_text",
    dataset_ids_sql="SELECT t.file_id FROM extracted_text t JOIN file f ON f.id = t.file_id "
    "WHERE f.dataset_id = :dataset_id",
    changed_sql=(
        "SELECT file_id FROM extracted_text WHERE date_last_updated > :since",
        "SELECT t.file_id FROM extracted_text t JOIN file f ON f.id = t.file_id WHERE f.date_updated > :since",
    ),
    tables=frozenset({"extracted_text", "file"}),
)


class ElasticsearchExtractedTextRepository(ExtractedTextRepository):
    """Extracted-text reads over the `cipher-texts` index."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = TEXTS.alias

    @override
    async def get_by_file_id(self, file_id: str) -> ExtractedText | None:
        source = await get_source(self.client, self.index, file_id)
        return from_source(source, ExtractedText) if source else None

    @override
    async def get_email_copies(
        self, meaningful_hash: str, exclude_file_id: str, dataset_ids: frozenset[str] | None
    ) -> list[str]:
        response = await self.client.search(
            index=self.index,
            query=bool_query(
                filters=[
                    {"term": {"search.meaningful_hash": meaningful_hash}},
                    *terms("search.dataset_id", dataset_ids and sorted(dataset_ids)),
                ],
                must_not=[{"term": {"file_id": exclude_file_id}}],
            ),
            sort=[{"file_id": "asc"}],
            size=_SCAN,
            source_includes=["file_id"],
        )
        return [hit["_source"]["file_id"] for hit in response["hits"]["hits"]]

    @override
    async def get_conversation_emails(
        self, conversation_id: str, file_id: str, dataset_ids: frozenset[str] | None
    ) -> list[ConversationEmailText]:
        return await self._conversation(
            filters=[{"term": {"search.conversation_id": conversation_id}}],
            file_id=file_id,
            dataset_ids=dataset_ids,
        )

    @override
    async def get_subject_candidates(
        self, subject_key: str, file_id: str, date_from: datetime, date_to: datetime, dataset_id: str
    ) -> list[ConversationEmailText]:
        pattern = "*" + subject_key.replace("\\", "\\\\").replace("*", "\\*").replace("?", "\\?") + "*"
        return await self._conversation(
            filters=[
                {"term": {"search.filetype_group": "email"}},
                {"wildcard": {"search.title_lower": {"value": pattern}}},
                {"range": {"search.date_sent": {"gte": date_from.isoformat(), "lte": date_to.isoformat()}}},
            ],
            file_id=file_id,
            dataset_ids=frozenset({dataset_id}),
        )

    async def _conversation(
        self, *, filters: list[dict], file_id: str, dataset_ids: frozenset[str] | None
    ) -> list[ConversationEmailText]:
        """One email per message key (copies listed once, `file_id` preferred), the first 500 keys, by date."""
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=[*filters, *terms("search.dataset_id", dataset_ids and sorted(dataset_ids))]),
            size=_SCAN,
            source_includes=["file_id", "content", "search"],
        )

        def rank(source: dict) -> tuple[bool, str]:
            return source["file_id"] != file_id, source["file_id"]

        chosen: dict[str, dict] = {}
        for hit in response["hits"]["hits"]:
            source = hit["_source"]
            key = source["search"]["message_key"]
            if key not in chosen or rank(source) < rank(chosen[key]):
                chosen[key] = source
        kept = [chosen[key] for key in sorted(chosen, key=str.encode)[:MAX_CONVERSATION_EMAILS]]
        emails = [
            ConversationEmailText(
                email=ConversationEmail(
                    file_id=source["file_id"],
                    title=source["search"]["title"],
                    from_name=source["search"]["from_name"],
                    from_address=source["search"]["from_address"],
                    date_sent=source["search"]["date_sent"],
                ),
                text=(source["content"] or "")[:MAX_CONVERSATION_TEXT_CHARS],
            )
            for source in kept
        ]
        return sorted(
            emails, key=lambda member: (member.email.date_sent is None, member.email.date_sent or datetime.min)
        )
