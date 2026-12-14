"""Tag vocabulary: built-in tags, described tags, and the steps an analyst's label queues.

The database tests use the dev Postgres from `.env` (`POSTGRES__*`, like the API). Each runs in a transaction
that is rolled back, on datasets made for it.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from cipher.schemas._base.common import ModelTagType
from cipher.schemas._base.exceptions import EntityAlreadyExistsError
from cipher.schemas.ingestion.enrichment import EnrichmentType
from cipher.schemas.interaction.tag import (
    BUILT_IN_TAGS,
    IDENTITY_DOCUMENT_TAG,
    TAG_STEPS,
    TagDefinitionCreate,
    TagSource,
    TagTargetType,
)


def test_identity_document_label_starts_identity_document_reading():
    assert TAG_STEPS == {(TagTargetType.CONTENT, IDENTITY_DOCUMENT_TAG): EnrichmentType.IDENTITY_DOCUMENT}


def test_built_in_tags_are_described_and_unique():
    keys = [(tag.target_type, tag.name.lower()) for tag in BUILT_IN_TAGS]
    assert len(keys) == len(set(keys))
    assert all(tag.description and tag.is_built_in for tag in BUILT_IN_TAGS)


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


async def _content(session, *, copies: int, read: int) -> tuple[str, str, list[str]]:
    """A test user, and `copies` files of one random content in their own datasets, `read` of them with a document."""
    now = datetime.now(UTC)
    user_id, sha256 = str(uuid4()), uuid4().hex * 2
    await session.execute(
        text(
            """INSERT INTO "user" (id, name, email, date_created, date_updated)
               VALUES (:id, 'Tag Test', :email, :now, :now)"""
        ),
        {"id": user_id, "email": f"tag-test-{user_id}@example.test", "now": now},
    )
    file_ids = []
    for number in range(copies):
        dataset_id, file_id = str(uuid4()), str(uuid4())
        await session.execute(
            text(
                """INSERT INTO dataset (id, name, date_created, date_last_updated)
                   VALUES (:id, :name, :now, :now)"""
            ),
            {"id": dataset_id, "name": f"tag-vocabulary-test-{dataset_id}", "now": now},
        )
        await session.execute(
            text(
                """INSERT INTO file (id, dataset_id, filename, filetype_group, filetype, md5, mime_type, path,
                                     sha256, size, uri, date_loaded)
                   VALUES (:id, :dataset_id, 'card.jpg', 'image', 'jpeg', :md5, 'image/jpeg', '/card.jpg',
                           :sha256, 1, 'file:///card.jpg', :now)"""
            ),
            {"id": file_id, "dataset_id": dataset_id, "md5": sha256[:32], "sha256": sha256, "now": now},
        )
        if number < read:
            await session.execute(
                text(
                    """INSERT INTO identity_document (id, dataset_id, sha256, document_type)
                       VALUES (:id, :dataset_id, :sha256, 'passport')"""
                ),
                {"id": str(uuid4()), "dataset_id": dataset_id, "sha256": sha256},
            )
        file_ids.append(file_id)
    await session.flush()
    return user_id, sha256, file_ids


async def _pending(session, file_ids: list[str]) -> set[str]:
    rows = await session.execute(
        text(
            """SELECT enrichable_id FROM enrichment WHERE enrichment_type = 'IDENTITY_DOCUMENT'
               AND status = 'PENDING' AND enrichable_id = ANY(:ids)"""
        ),
        {"ids": file_ids},
    )
    return set(rows.scalars())


async def test_analyst_label_queues_unread_copies_only(session):
    from cipher.datastores.postgres.repositories.tag import PostgresTagRepository

    user_id, sha256, (read_copy, unread_copy) = await _content(session, copies=2, read=1)
    tags = PostgresTagRepository(session)
    await tags.label(
        target_type=TagTargetType.CONTENT,
        target_ids=[sha256],
        tag=IDENTITY_DOCUMENT_TAG,
        label=ModelTagType.POSITIVE,
        source=TagSource.user(user_id),
    )
    assert await _pending(session, [read_copy, unread_copy]) == {unread_copy}
    [status] = await tags.step_status(target_type=TagTargetType.CONTENT, target_id=sha256)
    assert (status.step, status.pending, status.found) == (EnrichmentType.IDENTITY_DOCUMENT, 1, 1)


async def test_model_and_negative_labels_queue_nothing(session):
    from cipher.datastores.postgres.repositories.tag import PostgresTagRepository

    user_id, sha256, file_ids = await _content(session, copies=1, read=0)
    tags = PostgresTagRepository(session)
    for label, source in (
        (ModelTagType.POSITIVE, TagSource.model("test-model")),
        (ModelTagType.NEGATIVE, TagSource.user(user_id)),
    ):
        await tags.label(
            target_type=TagTargetType.CONTENT,
            target_ids=[sha256],
            tag=IDENTITY_DOCUMENT_TAG,
            label=label,
            source=source,
        )
    assert await _pending(session, file_ids) == set()
    assert await tags.step_status(target_type=TagTargetType.CONTENT, target_id=sha256) == []


async def test_described_tags_join_the_vocabulary_and_names_stay_unique(session):
    from cipher.datastores.postgres.repositories.tag import PostgresTagRepository

    user_id, _, _ = await _content(session, copies=0, read=0)
    tags = PostgresTagRepository(session)
    name = f"tag_test_{uuid4().hex[:8]}"
    created = await tags.define(
        TagDefinitionCreate(name=name, target_type=TagTargetType.CONTENT, description="A test tag."), user_id=user_id
    )
    assert (created.name, created.description, created.count) == (name, "A test tag.", 0)
    vocabulary = {tag.name: tag for tag in await tags.definitions(target_type=TagTargetType.CONTENT)}
    assert vocabulary[name].description == "A test tag."
    assert vocabulary[IDENTITY_DOCUMENT_TAG].step == EnrichmentType.IDENTITY_DOCUMENT
    for taken in (name.upper(), IDENTITY_DOCUMENT_TAG.upper()):
        with pytest.raises(EntityAlreadyExistsError):
            await tags.define(
                TagDefinitionCreate(name=taken, target_type=TagTargetType.CONTENT, description="Again."),
                user_id=user_id,
            )
    # The same name on another kind of target is a different tag.
    await tags.define(
        TagDefinitionCreate(name=name, target_type=TagTargetType.ENTITY, description="Another."), user_id=user_id
    )
