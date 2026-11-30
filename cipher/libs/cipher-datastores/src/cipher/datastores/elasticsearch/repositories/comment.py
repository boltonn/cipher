"""Comments on Elasticsearch. Each document is the `Comment` Postgres returns plus its author's name."""

from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.comment import CommentRepository
from cipher.datastores.elasticsearch.read_model import (
    IndexSpec,
    bool_query,
    document,
    from_source,
    get_source,
    search_page,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.schemas.interaction.comment import Comment, CommentableType, CommentPublic
from elasticsearch import AsyncElasticsearch

COMMENTS = IndexSpec(name="comments", properties={"content": {"type": "text", "analyzer": "standard"}})


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = await session.execute(
        text('SELECT c.*, u.name AS user_name FROM comment c JOIN "user" u ON u.id = c.user_id WHERE c.id = ANY(:ids)'),
        {"ids": ids},
    )
    return [
        (row["id"], document(Comment.model_validate(dict(row)), user_name=row["user_name"])) for row in rows.mappings()
    ]


COMMENT_PROJECTION = Projection(
    spec=COMMENTS,
    repository="comment",
    build=_build,
    all_ids_sql="SELECT id FROM comment",
    changed_sql=(
        "SELECT id FROM comment WHERE date_updated > :since",
        'SELECT c.id FROM comment c JOIN "user" u ON u.id = c.user_id WHERE u.date_updated > :since',
    ),
    tables=frozenset({"comment", "user"}),
)


class ElasticsearchCommentRepository(CommentRepository):
    """Comment reads over the `cipher-comments` index."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = COMMENTS.alias

    @override
    async def get_comments(self, commentable_type: CommentableType, commentable_id: str) -> list[CommentPublic]:
        found = await search_page(
            self.client,
            self.index,
            query=bool_query(
                filters=[
                    {"term": {"commentable_type": CommentableType(commentable_type).value}},
                    {"term": {"commentable_id": commentable_id}},
                ]
            ),
            sort=[{"date_created": "asc"}, {"id": "asc"}],
            limit=10_000,
            source_excludes=[],
        )
        return [
            CommentPublic(**from_source(source, Comment).model_dump(), user_name=source["search"]["user_name"])
            for source in found.sources
        ]

    @override
    async def get_comment_by_id(self, comment_id: str) -> Comment | None:
        source = await get_source(self.client, self.index, comment_id)
        return from_source(source, Comment) if source else None
