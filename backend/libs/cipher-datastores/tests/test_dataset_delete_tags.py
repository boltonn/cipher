"""Deleting a dataset deletes the tags on what is gone with it, never on content another dataset still holds."""

from uuid import uuid4

import pytest_asyncio
from sqlalchemy import text

from cipher.datastores.postgres.repositories.dataset import PostgresDatasetRepository
from cipher.datastores.postgres.repositories.display_name import name_spellings
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.schemas._base.common import ModelTagType
from cipher.schemas.interaction.tag import TagSource, TagTargetType


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


async def _dataset(session) -> str:
    dataset_id = str(uuid4())
    await session.execute(
        text("INSERT INTO dataset (id, name, date_created, date_last_updated) VALUES (:id, :name, now(), now())"),
        {"id": dataset_id, "name": f"delete-tags-test-{dataset_id}"},
    )
    return dataset_id


async def _file(session, *, dataset_id: str, sha256: str) -> None:
    await session.execute(
        text(
            """INSERT INTO file (id, dataset_id, filename, filetype_group, filetype, md5, mime_type, path,
                                 sha256, size, uri, date_loaded)
               VALUES (:id, :dataset_id, 'scan.png', 'image', 'png', :md5, 'image/png', :path,
                       :sha256, 1, 'file:///scan.png', now())"""
        ),
        {
            "id": str(uuid4()),
            "dataset_id": dataset_id,
            "md5": sha256[:32],
            "sha256": sha256,
            "path": f"/{sha256[:8]}.png",
        },
    )


async def _tagged(session, *, target_type: TagTargetType, target_id: str) -> bool:
    count = await session.scalar(
        text("SELECT count(*) FROM tag WHERE target_type = :kind AND target_id = :id"),
        {"kind": target_type.name, "id": target_id},
    )
    return bool(count)


async def test_dataset_delete_keeps_tags_on_content_other_datasets_hold(session):
    deleted, kept = await _dataset(session), await _dataset(session)
    shared, only_here = uuid4().hex * 2, uuid4().hex * 2
    await _file(session, dataset_id=deleted, sha256=shared)
    await _file(session, dataset_id=kept, sha256=shared)
    await _file(session, dataset_id=deleted, sha256=only_here)
    entity_id = str(uuid4())
    await session.execute(
        text(
            """INSERT INTO entity (id, entity_type, dataset_ids, display_name_normalized, aliases, tags, source,
                                   is_verified, date_created, date_updated)
               VALUES (:id, 'ORGANIZATION', ARRAY[CAST(:dataset_id AS text)], 'delete tags test org', '[]', '[]', 'MANUAL', false,
                       now(), now())"""
        ),
        {"id": entity_id, "dataset_id": deleted},
    )
    tags = PostgresTagRepository(session=session)
    for target_type, target_id in [
        (TagTargetType.CONTENT, shared),
        (TagTargetType.CONTENT, only_here),
        (TagTargetType.ENTITY, entity_id),
    ]:
        await tags.label(
            target_type=target_type,
            target_ids=[target_id],
            tag="delete_tags_test",
            label=ModelTagType.POSITIVE,
            source=TagSource.model("test"),
        )

    assert await PostgresDatasetRepository(session=session).delete_dataset(dataset_id=deleted)

    assert await _tagged(session, target_type=TagTargetType.CONTENT, target_id=shared)
    assert not await _tagged(session, target_type=TagTargetType.CONTENT, target_id=only_here)
    assert not await _tagged(session, target_type=TagTargetType.ENTITY, target_id=entity_id)


async def test_dataset_delete_handles_more_files_than_a_query_has_parameters(session):
    dataset_id = await _dataset(session)
    await session.execute(
        text(
            """INSERT INTO file (id, dataset_id, filename, filetype_group, filetype, md5, mime_type, path,
                                 sha256, size, uri, date_loaded)
               SELECT gen_random_uuid()::text, :dataset_id, 'mail.eml', 'email', 'eml', md5(n::text), 'message/rfc822',
                      '/' || n, 'many-files-test-' || n, 1, 'file:///mail.eml', now()
               FROM generate_series(1, 33000) n"""
        ),
        {"dataset_id": dataset_id},
    )

    assert await PostgresDatasetRepository(session=session).delete_dataset(dataset_id=dataset_id)


async def test_name_spellings_takes_more_entities_than_a_query_has_parameters(session):
    assert await name_spellings(session, [str(uuid4()) for _ in range(33_000)]) == {}
