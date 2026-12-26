"""User reads and writes the API uses (who is calling, their memberships, listings), independent of the backend.

A membership changed outside the API (an entitlement sync) applies once `cipher sync-search` runs. See
docs/datastores.md.
"""

from abc import ABC, abstractmethod

from cipher.schemas.ingestion.user import PaginatedUsersResponse, User, UserCreate, UsersRequest, UserUpdate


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

    @abstractmethod
    async def create(self, user: UserCreate) -> User:
        """Create a new user; raises if the email is taken."""

    @abstractmethod
    async def update(self, user_id: str, data: UserUpdate) -> User | None:
        """Update a user's provided fields; None if not found."""

    @abstractmethod
    async def delete(self, user_id: str) -> bool:
        """Delete a user by ID. Returns True if deleted, False if not found."""

    @abstractmethod
    async def set_selected_dataset_ids(self, user: User, dataset_ids: list[str]) -> list[str]:
        """Replace the user's selection; missing or inaccessible datasets are dropped. Returns what was stored."""

    @abstractmethod
    async def grant_dataset_access(self, user_id: str, dataset_ids: list[str]) -> None:
        """Add memberships (existing ones are kept as-is)."""

    @abstractmethod
    async def revoke_dataset_access(self, user_id: str, dataset_ids: list[str]) -> bool:
        """Remove memberships. Returns True if any were removed."""

    @abstractmethod
    async def set_dataset_access(self, user_id: str, dataset_ids: list[str]) -> list[str]:
        """Make a user's memberships exactly `dataset_ids` -- the entry point for an entitlement sync.

        IDs of datasets that don't exist here (not processed yet) are ignored, so a sync can pass
        everything the upstream source grants. Returns the membership as stored.
        """
