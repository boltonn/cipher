"""Admin-only management. Every route here requires `user.is_admin`; add sub-areas as `/admin/<area>`."""

from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from setfitcv.train import TrainingConfig

from cipher.api.deps.access import invalidate_access
from cipher.api.deps.authentication import AdminUserDep
from cipher.api.deps.connections import RequestTransactionDep
from cipher.api.deps.datastores import TagRepositoryDep, UserRepositoryDep
from cipher.api.deps.postgres import DatabaseMetricsRepositoryDep
from cipher.schemas.ingestion.database_metrics import DatabaseMetrics, DatasetDatabaseUsage
from cipher.schemas.ingestion.user import (
    PaginatedUsersResponse,
    User,
    UserCreate,
    UserDatasetsUpdate,
    UsersRequest,
    UserUpdate,
)
from cipher.schemas.interaction.tag import BLANK_TAG, TagTargetType, TagTrainingReadiness

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[AdminUserDep])


async def _existing_user(id: str, datastore: UserRepositoryDep) -> str:
    if await datastore.get_by_id(user_id=id) is None:
        raise HTTPException(status_code=404, detail=f"User not found: {id}")
    return id


ExistingUserIdDep = Annotated[str, Depends(_existing_user)]


@router.get("/users", summary="List users", response_model=PaginatedUsersResponse)
async def list_users(params: Annotated[UsersRequest, Depends()], datastore: UserRepositoryDep):
    """Page through users, optionally matching name or email."""
    return await datastore.list_users(request=params)


@router.post("/users", summary="Create a user", response_model=User, status_code=status.HTTP_201_CREATED)
async def create_user(data: UserCreate, datastore: UserRepositoryDep) -> User:
    """Add a user (duplicate emails are rejected)."""
    return await datastore.create(user=data)


@router.get("/users/{id}", summary="Get user by ID", response_model=User)
async def get_user_by_id(id: ExistingUserIdDep, datastore: UserRepositoryDep) -> User | None:
    """Any user's profile."""
    return await datastore.get_by_id(user_id=id)


@router.patch("/users/{id}", summary="Update a user", response_model=User)
async def update_user(
    id: ExistingUserIdDep,
    data: UserUpdate,
    admin: AdminUserDep,
    datastore: UserRepositoryDep,
    transaction: RequestTransactionDep,
):
    """Change a user's name, email or admin flag (you can't remove your own admin)."""
    if id == admin.id and data.is_admin is False:
        raise HTTPException(status_code=400, detail="You can't remove your own admin access.")
    user = await datastore.update(user_id=id, data=data)
    transaction.after_commit(partial(invalidate_access, user_id=id))
    return user


@router.delete("/users/{id}", summary="Delete a user", status_code=204)
async def delete_user(
    id: ExistingUserIdDep, admin: AdminUserDep, datastore: UserRepositoryDep, transaction: RequestTransactionDep
) -> None:
    """Remove a user and their dataset memberships."""
    if id == admin.id:
        raise HTTPException(status_code=400, detail="You can't delete yourself.")
    await datastore.delete(user_id=id)
    transaction.after_commit(partial(invalidate_access, user_id=id))


@router.get("/users/{id}/datasets", summary="IDs of the datasets a user is a member of", response_model=list[str])
async def get_user_datasets(id: ExistingUserIdDep, datastore: UserRepositoryDep) -> list[str]:
    """A user's dataset memberships."""
    return await datastore.get_dataset_ids(user_id=id)


@router.put("/users/{id}/datasets", summary="Replace a user's dataset memberships", response_model=list[str])
async def set_user_datasets(
    id: ExistingUserIdDep, data: UserDatasetsUpdate, datastore: UserRepositoryDep, transaction: RequestTransactionDep
) -> list[str]:
    """Make the user a member of exactly these datasets (unknown dataset IDs are ignored)."""
    dataset_ids = await datastore.set_dataset_access(user_id=id, dataset_ids=data.dataset_ids)
    transaction.after_commit(partial(invalidate_access, user_id=id))
    return dataset_ids


@router.put("/users/{id}/datasets/{dataset_id}", summary="Add a user to a dataset", status_code=204)
async def grant_dataset_access(
    id: ExistingUserIdDep, dataset_id: str, datastore: UserRepositoryDep, transaction: RequestTransactionDep
) -> None:
    """Grant one dataset membership (no-op if it exists)."""
    await datastore.grant_dataset_access(user_id=id, dataset_ids=[dataset_id])
    transaction.after_commit(partial(invalidate_access, user_id=id))


@router.delete("/users/{id}/datasets/{dataset_id}", summary="Remove a user from a dataset", status_code=204)
async def revoke_dataset_access(
    id: ExistingUserIdDep, dataset_id: str, datastore: UserRepositoryDep, transaction: RequestTransactionDep
) -> None:
    """Revoke one dataset membership."""
    if not await datastore.revoke_dataset_access(user_id=id, dataset_ids=[dataset_id]):
        raise HTTPException(status_code=404, detail="That user isn't a member of that dataset.")
    transaction.after_commit(partial(invalidate_access, user_id=id))


@router.get("/database", summary="Database metrics", response_model=DatabaseMetrics)
async def get_database_metrics(datastore: DatabaseMetricsRepositoryDep) -> DatabaseMetrics:
    """Postgres size, each table's footprint and row count, and an estimated breakdown by dataset."""
    return await datastore.get_metrics()


@router.get(
    "/database/datasets/{dataset_id}", summary="One dataset's database usage", response_model=DatasetDatabaseUsage
)
async def get_dataset_database_usage(dataset_id: str, datastore: DatabaseMetricsRepositoryDep) -> DatasetDatabaseUsage:
    """A dataset's rows and estimated bytes (including indexes) in each table it has data in."""
    usage = await datastore.get_dataset_usage(dataset_id=dataset_id)
    if usage is None:
        raise HTTPException(status_code=404, detail=f"Dataset not found: {dataset_id}")
    return usage


@router.get(
    "/tag-training",
    summary="Analyst labels per image tag, and which tags have enough to train a classifier head",
    response_model=list[TagTrainingReadiness],
    response_model_by_alias=True,
)
async def tag_training_readiness(admin: AdminUserDep, datastore: TagRepositoryDep) -> list[TagTrainingReadiness]:
    """Image (content) tags only -- the ones `cipher train-image-heads` learns; readiest first."""
    min_positives = TrainingConfig().min_positives
    rows = [
        TagTrainingReadiness(
            tag=row.tag,
            positives=row.labelled,
            negatives=row.rejected,
            min_positives=min_positives,
            is_ready=row.labelled >= min_positives,
        )
        for row in await datastore.stats(user_id=admin.id)
        if row.target_type == TagTargetType.CONTENT and row.tag != BLANK_TAG and (row.labelled or row.rejected)
    ]
    return sorted(rows, key=lambda row: (-row.positives, row.tag))
