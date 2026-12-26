"""Dataset access: which datasets the current user may see, and guards that enforce it.

Dataset *content* -- files, extracted text, chunks, images/faces, mentions and email counts -- is
guarded here, route by route. Knowledge (entities, relationships, events and their details)
belongs to one or more datasets and is guarded by Postgres row-level security instead: this
dependency scopes every transaction of the request to the user's datasets
(`cipher.datastores.postgres.scope`), so a row outside them is simply not there. Every router
depends on it (`main.py`), so no route can forget. See docs/access-control.md.

Route usage:
    id: DatasetIdDep                 -- `{id}` path param, must be a dataset the user can access
    dataset_id: DatasetIdQueryDep    -- `?datasetId=` query param, same check
    dataset_ids: DatasetIdsQueryDep  -- `?datasetIds=` (repeated), every one must be accessible
    mention: MentionDep              -- `{mention_id}` path param, the mention's dataset must be accessible
    access: DatasetAccessDep         -- for bodies/filters: `access.require(...)`, `access.scoped(model)`

Admins can access every dataset. Everyone else needs membership (`user_dataset_access`); open
datasets (`dataset.is_open`, reference decks) are readable by everyone. Both are cached briefly
per process and dropped immediately when changed through the API.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Protocol, Self

from fastapi import Depends, HTTPException, Query, status
from sqlalchemy import select

from cipher.api.deps.authentication import CurrentUserDep, forget_users, settings
from cipher.api.deps.connections import (
    Datastores,
    DatastoresDep,
    RequestTransaction,
    RequestTransactionDep,
    get_session,
)
from cipher.api.deps.datastores import MentionRepositoryDep, UserRepositoryDep
from cipher.datastores.base.file import FileRepository
from cipher.datastores.postgres.scope import Scope, restrict_to
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.schemas._base.exceptions import EntityNotFoundError
from cipher.schemas.graph.mention import Mention
from cipher.schemas.ingestion.dataset import DatasetKind, DiscoverableMatch, DiscoverableMatches
from cipher.schemas.ingestion.user import User
from cipher.utils.cache import TTLCache

# Matches no dataset: keeps a "restrict to these datasets" filter non-empty when the user has none,
# since repositories read an empty filter list as "no filter".
NO_DATASET = "__no_dataset__"


class DatasetScopedModel(Protocol):
    """A pydantic request/filter model carrying a `dataset_ids` scope (some also a single `dataset_id` filter)."""

    dataset_ids: list[str] | None

    def model_copy(self, *, update: dict) -> Self:
        """Pydantic copy with updated fields."""
        ...


_memberships: TTLCache[str, frozenset[str]] = TTLCache(ttl_seconds=settings.access_cache_seconds)
_open_datasets: TTLCache[str, frozenset[str]] = TTLCache(ttl_seconds=settings.access_cache_seconds)
_discoverable: TTLCache[str, dict[str, str]] = TTLCache(ttl_seconds=settings.access_cache_seconds)


def invalidate_access(user_id: str | None = None) -> None:
    """Make a membership or user change apply on the next request (one user, or everyone)."""
    if user_id is None:
        _memberships.clear()
        _open_datasets.clear()
        _discoverable.clear()
    else:
        _memberships.pop(user_id)
    forget_users()


def _forbidden() -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You don't have access to that dataset.")


@dataclass(frozen=True)
class DatasetAccess:
    """Which datasets the current user may see; `dataset_ids=None` means every dataset (admin).

    `dataset_ids` are memberships (read and write); `open_ids` are open datasets, readable only.
    """

    user: User
    dataset_ids: frozenset[str] | None
    open_ids: frozenset[str] = frozenset()

    def allows(self, dataset_id: str | None) -> bool:
        """Whether the user is a member of this dataset (or an admin)."""
        return self.dataset_ids is None or dataset_id in self.dataset_ids

    def can_read(self, dataset_id: str | None) -> bool:
        """Whether the user can read this dataset: a member, or it's open."""
        return self.allows(dataset_id) or dataset_id in self.open_ids

    def require_read(self, *dataset_ids: str | None) -> None:
        """Raise 403 unless the user can read at least one of these datasets."""
        if not any(self.can_read(dataset_id) for dataset_id in dataset_ids):
            raise _forbidden()

    def require(self, *dataset_ids: str | None) -> None:
        """Raise 403 unless the user can access at least one of these datasets (content can live in several)."""
        if not any(self.allows(dataset_id) for dataset_id in dataset_ids):
            raise _forbidden()

    def require_any(self, dataset_ids: list[str]) -> None:
        """Raise 403 unless the user can access one of a shared row's `dataset_ids` (none: admins only)."""
        self.require(*(dataset_ids or [None]))

    def accessible(self, dataset_ids: list[str]) -> list[str]:
        """The datasets of a shared row the user can access, in order."""
        return [dataset_id for dataset_id in dataset_ids if self.allows(dataset_id)]

    def require_all(self, *dataset_ids: str) -> None:
        """Raise 403 unless the user can access every one of these datasets."""
        if not all(self.allows(dataset_id) for dataset_id in dataset_ids):
            raise _forbidden()

    def scope(self, requested: list[str] | None) -> list[str] | None:
        """A dataset filter limited to what the user can access.

        Explicitly requested datasets must all be accessible (403 otherwise); no request means
        "all of mine" -- `None` (unfiltered) for an admin.
        """
        if requested:
            for dataset_id in requested:
                self.require_read(dataset_id)
            return requested
        if self.dataset_ids is None:
            return None
        return sorted(self.dataset_ids | self.open_ids) or [NO_DATASET]

    def narrow(self, dataset_ids: list[str] | None) -> "DatasetAccess":
        """This access limited to some of its datasets (each must be accessible); none keeps it whole."""
        if not dataset_ids:
            return self
        for dataset_id in dataset_ids:
            self.require_read(dataset_id)
        narrowed = frozenset(dataset_ids)
        return DatasetAccess(
            user=self.user,
            dataset_ids=narrowed if self.dataset_ids is None else narrowed & self.dataset_ids,
            open_ids=narrowed & self.open_ids,
        )

    def restrict(self) -> None:
        """Limit the request's later Postgres transactions to these datasets (no-op for an admin)."""
        if self.dataset_ids is None:
            restrict_to(None)
        else:
            restrict_to(Scope(readable=self.dataset_ids | self.open_ids, writable=self.dataset_ids))

    def scoped[M: DatasetScopedModel](self, model: M) -> M:
        """A copy of a request/filter model limited to what the user can access.

        Works on any model with a `dataset_ids` scope, and an optional single `dataset_id` filter (chunk
        filters, mention search, email counts): a requested dataset must be accessible, and an unset
        `dataset_ids` becomes the user's datasets (None for an admin).
        """
        if dataset_id := getattr(model, "dataset_id", None):
            self.require(dataset_id)
        return model.model_copy(update={"dataset_ids": self.scope(model.dataset_ids)})


async def _get_open_dataset_ids(stores: Datastores) -> frozenset[str]:
    cached = _open_datasets.get("open")
    if cached is not None:
        return cached
    async with get_session(stores) as session:
        rows = await session.execute(select(DatasetTable.id).where(DatasetTable.is_open))
        return _open_datasets.set("open", frozenset(rows.scalars()))


async def discoverable_datasets(access: DatasetAccess, stores: Datastores) -> dict[str, str]:
    """Discoverable files datasets this user can't read, by id -> name (none for an admin)."""
    if access.dataset_ids is None:
        return {}
    discoverable = _discoverable.get("discoverable")
    if discoverable is None:
        async with get_session(stores) as session:
            rows = await session.execute(
                select(DatasetTable.id, DatasetTable.name).where(
                    DatasetTable.is_discoverable, DatasetTable.kind == DatasetKind.FILES
                )
            )
            discoverable = _discoverable.set("discoverable", {row.id: row.name for row in rows})
    return {dataset_id: name for dataset_id, name in discoverable.items() if not access.can_read(dataset_id)}


async def match_discoverable(
    *,
    access: DatasetAccess,
    stores: Datastores,
    transaction: RequestTransaction,
    has_match: Callable[[str], Awaitable[bool]],
) -> DiscoverableMatches:
    """Names of the datasets this user can't open that also have results for their search.

    Lets the page say "Harbor Files also has matches" so they can ask to join it, without showing what matched.
    For example, a user in dataset A searches "Wexley"; B and C are discoverable but closed to them:

        has_match(B) -> searches only B for "Wexley", finds a person -> True  -> B's name is returned
        has_match(C) -> searches only C for "Wexley", finds nothing  -> False -> C is left out

    Each route passes its own `has_match`, because "search" differs: entities, photos, faces or text. For that one
    call the database lets the request see only that dataset; afterwards the user's own access is put back.
    Every discoverable dataset is checked, however long that takes. Empty for admins, who see everything.

    Args:
        access: The reader's access (restored afterwards).
        stores: Connections, to list discoverable datasets.
        transaction: The request's transaction. Committed before each dataset, because a transaction keeps the
            access it began with: without that, every dataset would be checked with the first one's access.
        has_match: Repeats the user's search in one dataset (given its id) and answers yes or no. It should also
            filter by that id, so only that dataset is searched.

    Returns:
        The matching datasets, by name.
    """
    candidates = await discoverable_datasets(access=access, stores=stores)
    matches: list[DiscoverableMatch] = []
    try:
        for dataset_id, name in sorted(candidates.items(), key=lambda item: item[1].lower()):
            await transaction.commit()
            restrict_to(Scope(readable=frozenset({dataset_id}), writable=frozenset()))
            if await has_match(dataset_id):
                matches.append(DiscoverableMatch(dataset_id=dataset_id, dataset_name=name))
    finally:
        await transaction.commit()
        access.restrict()
    return DiscoverableMatches(datasets=matches)


async def get_dataset_access(
    user: CurrentUserDep, users: UserRepositoryDep, stores: DatastoresDep, transaction: RequestTransactionDep
) -> DatasetAccess:
    """The current user's dataset access (from the caches when warm), applied to the request's transactions."""
    if user.is_admin:
        access = DatasetAccess(user=user, dataset_ids=None)
    else:
        dataset_ids = _memberships.get(user.id)
        if dataset_ids is None:
            dataset_ids = _memberships.set(user.id, frozenset(await users.get_dataset_ids(user_id=user.id)))
        access = DatasetAccess(user=user, dataset_ids=dataset_ids, open_ids=await _get_open_dataset_ids(stores))
    # A transaction keeps the access it began with, and reading the memberships began one without any: end it, so
    # the route's own reads start a new one limited to this user's datasets.
    await transaction.commit()
    access.restrict()
    return access


DatasetAccessDep = Annotated[DatasetAccess, Depends(get_dataset_access)]


async def require_dataset(id: str, access: DatasetAccessDep) -> str:
    """Guard for a `{id}` dataset path param."""
    access.require(id)
    return id


async def require_dataset_query(dataset_id: Annotated[str, Query(alias="datasetId")], access: DatasetAccessDep) -> str:
    """Guard for a `?datasetId=` query param."""
    access.require(dataset_id)
    return dataset_id


async def require_datasets_query(
    dataset_ids: Annotated[list[str], Query(alias="datasetIds", min_length=1)], access: DatasetAccessDep
) -> list[str]:
    """Guard for a `?datasetIds=` query param: every listed dataset must be accessible."""
    access.require_all(*dataset_ids)
    return list(dict.fromkeys(dataset_ids))


DatasetIdDep = Annotated[str, Depends(require_dataset)]
DatasetIdQueryDep = Annotated[str, Depends(require_dataset_query)]
DatasetIdsQueryDep = Annotated[list[str], Depends(require_datasets_query)]


async def require_mention(mention_id: str, access: DatasetAccessDep, datastore: MentionRepositoryDep) -> Mention:
    """Guard for a `{mention_id}` path param: mentions quote file content, so their dataset must be accessible."""
    mention = await datastore.get_mention(mention_id)
    if mention is None:
        raise EntityNotFoundError("Mention", mention_id)
    access.require_any(mention.dataset_ids)
    return mention


MentionDep = Annotated[Mention, Depends(require_mention)]


async def require_content_access(*, sha256s: list[str], access: DatasetAccess, file_datastore: FileRepository) -> None:
    """403 unless every piece of content (an image, or a face's source image, by sha256) is in the user's datasets."""
    if access.dataset_ids is None or not sha256s:
        return
    visible = await file_datastore.sha256s_in_datasets(sha256s=sha256s, dataset_ids=list(access.dataset_ids))
    if set(sha256s) - visible:
        raise _forbidden()
