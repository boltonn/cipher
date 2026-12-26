"""Comment reads and writes the API uses, independent of the backend."""

from abc import ABC, abstractmethod

from cipher.schemas.interaction.comment import Comment, CommentableType, CommentCreate, CommentPublic, CommentUpdate


class CommentRepository(ABC):
    """Analysts' comments on datasets, entities, persons and other resources."""

    @abstractmethod
    async def get_comments(self, commentable_type: CommentableType, commentable_id: str) -> list[CommentPublic]:
        """All comments on a resource, oldest first, with authors' names."""

    @abstractmethod
    async def get_comment_by_id(self, comment_id: str) -> Comment | None:
        """A comment by id."""

    @abstractmethod
    async def add_comment(self, comment: CommentCreate) -> Comment:
        """Add a new comment."""

    @abstractmethod
    async def update_comment(self, comment_id: str, data: CommentUpdate) -> Comment | None:
        """Update a comment's content."""

    @abstractmethod
    async def delete_comment(self, comment_id: str) -> bool:
        """Delete a comment by ID."""

    @abstractmethod
    async def delete_by_commentable(self, commentable_type: CommentableType, commentable_id: str) -> int:
        """Delete every comment on a resource.

        `commentable_id` is polymorphic (no real FK), so these rows don't
        cascade-delete when the resource itself is hard-deleted (e.g. a
        dataset) -- call this first to avoid leaving orphaned comments behind.
        """
