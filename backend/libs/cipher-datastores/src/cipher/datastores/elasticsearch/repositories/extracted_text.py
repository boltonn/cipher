"""Extracted text on Elasticsearch, one document per copy: the text page and an email's copies and conversation.

Each document is the `ExtractedText` the Postgres repository returns for a file -- the shared text (`id`,
the text id, with its `dataset_ids`) seen through that copy, content stored, not indexed (text search runs
over chunks) -- plus `search`: the copy's dataset and filetype group, and the email fields conversations
are found by (meaningful hash, conversation id, message key, subject, date sent), which differ per copy.
"""

from datetime import datetime
from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.extracted_text import ExtractedTextRepository
from cipher.datastores.elasticsearch.read_model import (
    DATA_DATE,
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
from cipher.datastores.postgres.repositories.correspondence import content_date_sql
from cipher.schemas.content.email import ConversationEmail, ConversationEmailText
from cipher.schemas.content.extraction import TEXT_COLUMNS, ExtractedText
from cipher.schemas.graph.mention import MAX_COPIES
from cipher.schemas.ingestion.file import FileCopy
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
                "text_id": KEYWORD,
                "date_created": DATA_DATE,
                "display_name": NOT_INDEXED,
                "date_content": NOT_INDEXED,
                "filetype_group": KEYWORD,
                "meaningful_hash": KEYWORD,
                "conversation_id": KEYWORD,
                "message_key": KEYWORD,
                "title_lower": {"type": "keyword", "ignore_above": 8000},
                "sender": KEYWORD,
                "date_sent": DATA_DATE,
                "title": NOT_INDEXED,
                "from_name": NOT_INDEXED,
                "from_address": NOT_INDEXED,
            }
        },
    },
)

_CONTENT_DATE = content_date_sql()
_ROWS = f"""
SELECT t.*, f.id AS file_id, f.metadata AS file_metadata, f.dataset_id AS file_dataset_id, f.filetype_group,
       f.metadata->>'meaningful_hash' AS meaningful_hash, f.metadata->>'conversation_id' AS conversation_id,
       coalesce(f.metadata->>'meaningful_hash', f.metadata->>'message_id', f.id) AS message_key,
       f.metadata->>'title' AS title, lower(f.metadata->>'title') AS title_lower,
       f.metadata->'sent_from'->>'name' AS from_name, f.metadata->'sent_from'->>'value' AS from_address,
       lower(f.metadata->'sent_from'->>'value') AS sender,
       (f.metadata->>'date_sent')::timestamptz AS date_sent, f.date_created AS file_date_created,
       coalesce(nullif(f.metadata->>'title', ''), f.filename) AS display_name,
       coalesce({_CONTENT_DATE}, f.date_created) AS date_content
FROM file f JOIN extracted_text t ON t.id = f.text_id
WHERE f.id = ANY(:ids)
"""


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    docs = []
    for row in (await session.execute(text(_ROWS), {"ids": ids})).mappings():
        metadata = None
        if row["metadata"] is not None or row["file_metadata"] is not None:
            columns = {key: row[column] for key, column in TEXT_COLUMNS.items() if row[column] is not None}
            metadata = {**(row["file_metadata"] or {}), **(row["metadata"] or {}), **columns}
        extracted = ExtractedText.model_validate({**row, "metadata": metadata})
        date_sent, date_created, date_content = row["date_sent"], row["file_date_created"], row["date_content"]
        docs.append(
            (
                extracted.file_id,
                document(
                    extracted,
                    dataset_id=row["file_dataset_id"],
                    text_id=extracted.id,
                    date_created=date_created.isoformat() if date_created else None,
                    display_name=row["display_name"],
                    date_content=date_content.isoformat() if date_content else None,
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
    all_ids_sql="SELECT id FROM file WHERE text_id IS NOT NULL",
    dataset_ids_sql="SELECT id FROM file WHERE text_id IS NOT NULL AND dataset_id = :dataset_id",
    changed_sql=(
        "SELECT f.id FROM extracted_text t JOIN file f ON f.text_id = t.id WHERE t.date_last_updated > :since",
        "SELECT id FROM file WHERE text_id IS NOT NULL AND date_updated > :since",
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
    async def get_copy_cards(
        self, *, text_ids: list[str], dataset_ids: frozenset[str] | None
    ) -> dict[str, list[FileCopy]]:
        if not text_ids:
            return {}
        response = await self.client.search(
            index=self.index,
            query=bool_query(
                filters=[
                    {"terms": {"search.text_id": text_ids}},
                    *terms("search.dataset_id", dataset_ids and sorted(dataset_ids)),
                ]
            ),
            collapse={
                "field": "search.text_id",
                "inner_hits": {
                    "name": "copies",
                    "size": MAX_COPIES,
                    "sort": [{"search.date_created": "asc"}],
                    "_source": ["file_id", "search"],
                },
            },
            size=len(text_ids),
            source=False,
        )
        cards: dict[str, list[FileCopy]] = {}
        for hit in response["hits"]["hits"]:
            for inner in hit["inner_hits"]["copies"]["hits"]["hits"]:
                search = inner["_source"]["search"]
                cards.setdefault(search["text_id"], []).append(
                    FileCopy(
                        file_id=inner["_source"]["file_id"],
                        dataset_id=search["dataset_id"],
                        display_name=search["display_name"],
                        date=search["date_content"],
                    )
                )
        return cards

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
