"""Comment reads the API serves, independent of the backend. Writing comments stays on the Postgres class."""

from abc import ABC, abstractmethod

from cipher.schemas.interaction.comment import Comment, CommentableType, CommentPublic


class CommentRepository(ABC):
    """Analysts' comments on datasets, entities, persons and other resources."""

    @abstractmethod
    async def get_comments(self, commentable_type: CommentableType, commentable_id: str) -> list[CommentPublic]:
        """All comments on a resource, oldest first, with authors' names."""

    @abstractmethod
    async def get_comment_by_id(self, comment_id: str) -> Comment | None:
        """A comment by id."""
