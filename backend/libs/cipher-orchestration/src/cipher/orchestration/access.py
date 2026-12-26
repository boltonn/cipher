"""Users, dataset membership and decks from the command line (`cipher access ...`, `cipher deck ...`).

Writes go straight to Postgres, so the API's caches pick a change up within
`access_cache_seconds`. See docs/access-control.md.
"""

import csv
from collections import defaultdict
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories.dataset import PostgresDatasetRepository
from cipher.datastores.postgres.repositories.entity import PostgresEntityRepository
from cipher.datastores.postgres.repositories.user import PostgresUserRepository
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.user import UserDatasetAccessTable, UserTable
from cipher.schemas.ingestion.dataset import Dataset, DatasetCreate, DatasetKind
from cipher.schemas.ingestion.user import User, UserCreate


async def _user(session: AsyncSession, email: str) -> User:
    user = await PostgresUserRepository(session=session).get_by_email(email)
    if user is None:
        raise ValueError(f"No user with email {email} (add them with `cipher access add-user`)")
    return user


async def _dataset(session: AsyncSession, name: str) -> Dataset:
    dataset = await PostgresDatasetRepository(session=session).get_by_name(name)
    if dataset is None:
        raise ValueError(f"No dataset or deck named {name!r}")
    return dataset


async def list_users(session: AsyncSession) -> list[dict]:
    """Every user with their admin flag and how many datasets they're a member of."""
    memberships = (
        select(func.count())
        .where(UserDatasetAccessTable.user_id == UserTable.id)
        .correlate(UserTable)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(UserTable.email, UserTable.name, UserTable.is_admin, memberships.label("datasets")).order_by(
            UserTable.email
        )
    )
    return [dict(row._mapping) for row in rows]


async def add_user(session: AsyncSession, *, email: str, name: str, is_admin: bool) -> User:
    """Create a user (or return the existing one with that email)."""
    user = await PostgresUserRepository(session=session).get_or_create(
        UserCreate(name=name, email=email, is_admin=is_admin)
    )
    await session.commit()
    return user


async def grant(session: AsyncSession, *, email: str, dataset_names: list[str]) -> list[str]:
    """Make the user a member of these datasets or decks; returns their names."""
    user = await _user(session, email)
    datasets = [await _dataset(session, name) for name in dataset_names]
    await PostgresUserRepository(session=session).grant_dataset_access(
        user_id=user.id, dataset_ids=[d.id for d in datasets]
    )
    await session.commit()
    return [d.name for d in datasets]


async def revoke(session: AsyncSession, *, email: str, dataset_names: list[str]) -> bool:
    """Take the user out of these datasets or decks; False when they weren't a member of any."""
    user = await _user(session, email)
    datasets = [await _dataset(session, name) for name in dataset_names]
    was_member = await PostgresUserRepository(session=session).revoke_dataset_access(
        user_id=user.id, dataset_ids=[d.id for d in datasets]
    )
    await session.commit()
    return was_member


async def show(session: AsyncSession, *, email: str) -> dict:
    """A user and the datasets and decks they can see."""
    user = await _user(session, email)
    rows = await session.execute(
        select(DatasetTable.name, DatasetTable.kind, DatasetTable.is_open)
        .outerjoin(
            UserDatasetAccessTable,
            (UserDatasetAccessTable.dataset_id == DatasetTable.id) & (UserDatasetAccessTable.user_id == user.id),
        )
        .where(UserDatasetAccessTable.user_id.is_not(None) | DatasetTable.is_open)
        .order_by(DatasetTable.name)
    )
    visible = [
        {"name": row.name, "kind": row.kind.value, "access": "open" if row.is_open else "member"} for row in rows
    ]
    return {"email": user.email, "name": user.name, "is_admin": user.is_admin, "datasets": visible}


async def members(session: AsyncSession, *, dataset_name: str) -> list[dict]:
    """Who is a member of a dataset or deck."""
    dataset = await _dataset(session, dataset_name)
    users = await PostgresUserRepository(session=session).get_dataset_users(dataset_id=dataset.id)
    return [{"email": u.email, "name": u.name, "is_admin": u.is_admin} for u in users]


async def sync(session: AsyncSession, *, path: Path, dry_run: bool) -> dict[str, dict[str, list[str]]]:
    """Make memberships match a CSV with `email,dataset` columns (dataset = a dataset or deck name).

    Users not in the file are left alone; a listed user's memberships become exactly their rows.
    Returns what changed (or would change) per user.
    """
    wanted: dict[str, set[str]] = defaultdict(set)
    with path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            wanted[row["email"].strip()].add(row["dataset"].strip())
    ids_by_name = {row.name: row.id for row in await session.execute(select(DatasetTable.name, DatasetTable.id))}
    names_by_id = {dataset_id: name for name, dataset_id in ids_by_name.items()}
    unknown = sorted({name for names in wanted.values() for name in names} - ids_by_name.keys())
    if unknown:
        raise ValueError(f"No dataset or deck named: {', '.join(unknown)}")
    users = PostgresUserRepository(session=session)
    changes: dict[str, dict[str, list[str]]] = {}
    for email, names in wanted.items():
        user = await _user(session, email)
        target = {ids_by_name[name] for name in names}
        current = set(await users.get_dataset_ids(user_id=user.id))
        if target != current:
            changes[email] = {
                "added": sorted(names_by_id[i] for i in target - current),
                "removed": sorted(names_by_id[i] for i in current - target),
            }
            if not dry_run:
                await users.set_dataset_access(user_id=user.id, dataset_ids=sorted(target))
    await session.commit()
    return changes


async def create_deck(session: AsyncSession, *, name: str, description: str | None, is_open: bool) -> Dataset:
    """Create a deck (a dataset of curated knowledge, no files)."""
    datasets = PostgresDatasetRepository(session=session)
    if await datasets.get_by_name(name) is not None:
        raise ValueError(f"A dataset or deck named {name!r} already exists")
    deck = await datasets.add_dataset(
        DatasetCreate(name=name, description=description, kind=DatasetKind.DECK, is_open=is_open)
    )
    await session.commit()
    return deck


async def attach(session: AsyncSession, *, deck_name: str, entity_ids: list[str]) -> int:
    """Add entities to a dataset or deck; returns how many weren't in it already."""
    dataset = await _dataset(session, deck_name)
    attached = await PostgresEntityRepository(session=session).attach_to_dataset(
        entity_ids=entity_ids, dataset_id=dataset.id
    )
    await session.commit()
    return attached
