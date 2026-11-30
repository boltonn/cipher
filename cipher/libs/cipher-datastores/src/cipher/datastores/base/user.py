"""User reads the API serves (who is calling, their memberships, listings), independent of the backend.

Creating users and changing memberships stay on the Postgres class; API writes reach Elasticsearch
before the response returns. A membership changed outside the API (an entitlement sync) applies once
`cipher sync-search` runs. See docs/elasticsearch-read-model.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.ingestion.user import PaginatedUsersResponse, User, UsersRequest


class UserRepository(ABC):
    """Users and their dataset memberships."""

    @abstractmethod
    async def get_by_id(self, user_id: str) -> User | None:
        """A user by id."""

    @abstractmethod
    async def list_users(self, request: UsersRequest) -> PaginatedUsersResponse:
        """Users by name, optionally those whose name or email contains `query`."""

    @abstractmethod
    async def get_dataset_ids(self, user_id: str) -> list[str]:
        """The datasets a user is a member of (admins' implicit access not included)."""

    @abstractmethod
    async def get_dataset_users(self, dataset_id: str) -> list[User]:
        """A dataset's members, by name."""

    @abstractmethod
    async def get_selected_dataset_ids(self, user: User) -> list[str]:
        """The user's selected datasets that still exist and that they can still access."""
