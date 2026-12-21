"""A row several datasets share is deleted only by whoever holds all of them; anyone else takes their datasets off it."""

from uuid import uuid4

import pytest_asyncio
from sqlalchemy import select, text

from cipher.datastores.postgres.repositories.entity import PostgresEntityRepository
from cipher.datastores.postgres.scope import Scope, restrict_to
from cipher.datastores.postgres.shared_rows import delete_or_detach_dataset
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.schemas.graph.entity import EntityCreate, EntityType
from cipher.schemas.graph.entity_relationship import RelationshipType


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session
    restrict_to(None)


async def _dataset(session) -> str:
    dataset_id = str(uuid4())
    await session.execute(
        text("INSERT INTO dataset (id, name, date_created, date_last_updated) VALUES (:id, :name, now(), now())"),
        {"id": dataset_id, "name": f"shared-row-deletes-test-{dataset_id}"},
    )
    return dataset_id


async def _entity(session, *dataset_ids: str) -> str:
    entity = await PostgresEntityRepository(session=session).create_entity(
        EntityCreate(dataset_ids=list(dataset_ids), entity_type=EntityType.ORGANIZATION, display_name="Shared test org")
    )
    return entity.id


async def _datasets_of(session, table, row_id: str) -> list[str] | None:
    return await session.scalar(select(table.dataset_ids).where(table.id == row_id))


async def test_member_of_one_dataset_only_detaches_a_shared_entity_and_its_edges(session):
    mine, theirs = await _dataset(session), await _dataset(session)
    shared, other = await _entity(session, mine, theirs), await _entity(session, mine, theirs)
    edge = EntityRelationshipTable(
        dataset_ids=[mine, theirs],
        src_entity_id=shared,
        dst_entity_id=other,
        relationship_type=RelationshipType.CO_MENTION_OF,
    )
    session.add(edge)
    await session.flush()
    edge_id = edge.id

    restrict_to(Scope(readable=frozenset({mine}), writable=frozenset({mine})))
    removed = await PostgresEntityRepository(session=session).delete_entity(shared)
    restrict_to(None)

    assert removed.deleted == [] and removed.detached == [shared]
    assert await _datasets_of(session, EntityTable, shared) == [theirs]
    assert await _datasets_of(session, EntityRelationshipTable, edge_id) == [theirs]


async def test_member_of_every_dataset_deletes(session):
    mine, also_mine = await _dataset(session), await _dataset(session)
    entity_id = await _entity(session, mine, also_mine)

    restrict_to(Scope(readable=frozenset({mine, also_mine}), writable=frozenset({mine, also_mine})))
    removed = await PostgresEntityRepository(session=session).delete_entity(entity_id)
    restrict_to(None)

    assert removed.deleted == [entity_id]
    assert await _datasets_of(session, EntityTable, entity_id) is None


async def test_per_dataset_reset_deletes_its_own_rows_and_leaves_shared_ones(session):
    resetting, other = await _dataset(session), await _dataset(session)
    own, shared = await _entity(session, resetting), await _entity(session, resetting, other)

    removed = await delete_or_detach_dataset(session, EntityTable, dataset_id=resetting)

    assert removed.deleted == [own] and removed.detached == [shared]
    assert await _datasets_of(session, EntityTable, shared) == [other]
