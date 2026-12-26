"""Comments on Elasticsearch. Each document is the `Comment` Postgres returns plus its author's name."""

from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.comment import CommentRepository
from cipher.datastores.elasticsearch.indices import COMMENTS
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    get_source,
    search_page,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.registry import planned
from cipher.schemas.interaction.comment import Comment, CommentableType, CommentCreate, CommentPublic, CommentUpdate
from elasticsearch import AsyncElasticsearch

_ROWS = """
SELECT c.*, u.name AS user_name, coalesce(CASE c.commentable_type
    WHEN 'DATASET' THEN ARRAY[c.commentable_id]
    WHEN 'FILE' THEN (SELECT array_agg(f.dataset_id) FROM file f WHERE f.id = c.commentable_id)
    WHEN 'IMAGE' THEN (SELECT i.dataset_ids FROM image i WHERE i.id = c.commentable_id)
    WHEN 'ENTITY' THEN (SELECT e.dataset_ids FROM entity e WHERE e.id = c.commentable_id)
END, '{}') AS target_dataset_ids
FROM comment c JOIN "user" u ON u.id = c.user_id WHERE c.id = ANY(:ids)
"""
"""A comment belongs to the datasets of what it's on (enum columns store member names)."""
_ON = "SELECT c.id FROM comment c JOIN {table} t ON t.id = c.commentable_id AND c.commentable_type = '{kind}' "


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = await session.execute(text(_ROWS), {"ids": ids})
    return [
        (
            row["id"],
            document(
                Comment.model_validate(dict(row)),
                user_name=row["user_name"],
                dataset_ids=sorted(row["target_dataset_ids"]),
            ),
        )
        for row in rows.mappings()
    ]


COMMENT_PROJECTION = Projection(
    spec=COMMENTS,
    repository="comment",
    build=_build,
    all_ids_sql="SELECT id FROM comment",
    changed_sql=(
        "SELECT id FROM comment WHERE date_updated > :since",
        'SELECT c.id FROM comment c JOIN "user" u ON u.id = c.user_id WHERE u.date_updated > :since',
        *(
            _ON.format(table=table, kind=kind) + "WHERE t.date_updated > :since"
            for table, kind in (("file", "FILE"), ("image", "IMAGE"), ("entity", "ENTITY"))
        ),
    ),
    tables=frozenset({"comment", "user", "file", "image", "entity"}),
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

    @override
    @planned
    async def add_comment(self, comment: CommentCreate) -> Comment:
        raise NotImplementedError

    @override
    @planned
    async def update_comment(self, comment_id: str, data: CommentUpdate) -> Comment | None:
        raise NotImplementedError

    @override
    @planned
    async def delete_comment(self, comment_id: str) -> bool:
        raise NotImplementedError

    @override
    @planned
    async def delete_by_commentable(self, commentable_type: CommentableType, commentable_id: str) -> int:
        raise NotImplementedError
