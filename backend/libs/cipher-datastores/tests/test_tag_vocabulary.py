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
from cipher.schemas._base.exceptions import EntityAlreadyExistsError, EntityNotFoundError
from cipher.schemas.ingestion.enrichment import EnrichmentType
from cipher.schemas.interaction.tag import (
    BUILT_IN_TAGS,
    HAS_TEXT_TAG,
    IDENTITY_DOCUMENT_TAG,
    TAG_STEPS,
    TagDefinitionCreate,
    TagDefinitionUpdate,
    TagSource,
    TagTargetType,
)


def test_labels_that_start_a_step():
    assert TAG_STEPS == {
        (TagTargetType.CONTENT, IDENTITY_DOCUMENT_TAG): EnrichmentType.IDENTITY_DOCUMENT,
        (TagTargetType.CONTENT, HAS_TEXT_TAG): EnrichmentType.OCR,
    }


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
                    """INSERT INTO identity_document (id, dataset_ids, sha256, document_type)
                       VALUES (:id, ARRAY[cast(:dataset_id AS text)], :sha256, 'passport')"""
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


async def test_described_tags_carry_an_icon_and_built_in_icons_stay_in_code(session):
    from cipher.datastores.postgres.repositories.tag import PostgresTagRepository

    user_id, _, _ = await _content(session, copies=0, read=0)
    tags = PostgresTagRepository(session)
    name = f"tag_test_{uuid4().hex[:8]}"
    created = await tags.define(
        TagDefinitionCreate(name=name, target_type=TagTargetType.CONTENT, description="A test tag.", icon="receipt"),
        user_id=user_id,
    )
    assert created.icon == "receipt"
    await tags.update_definition(TagDefinitionUpdate(name=name.upper(), target_type=TagTargetType.CONTENT, icon="car"))
    vocabulary = {tag.name: tag for tag in await tags.definitions(target_type=TagTargetType.CONTENT)}
    assert vocabulary[name].icon == "car"
    assert vocabulary[IDENTITY_DOCUMENT_TAG].icon == "id-card"
    with pytest.raises(EntityNotFoundError):
        await tags.update_definition(
            TagDefinitionUpdate(name=IDENTITY_DOCUMENT_TAG, target_type=TagTargetType.CONTENT, icon="car")
        )


async def test_applied_tags_are_registered_and_can_be_described_later(session):
    from cipher.datastores.postgres.repositories.tag import PostgresTagRepository

    user_id, sha256, _ = await _content(session, copies=1, read=0)
    tags = PostgresTagRepository(session)
    by_person, by_model = f"tag_test_{uuid4().hex[:8]}", f"tag_test_{uuid4().hex[:8]}"
    await tags.label(
        target_type=TagTargetType.CONTENT,
        target_ids=[sha256],
        tag=by_person,
        label=ModelTagType.POSITIVE,
        source=TagSource.user(user_id),
        commit=False,
    )
    await tags.score(target_type=TagTargetType.CONTENT, tag=by_model, scores={sha256: 0.9}, model="test-model")
    rows = dict(
        (
            await session.execute(
                text("SELECT name, created_by FROM tag_definition WHERE name IN (:a, :b)"),
                {"a": by_person, "b": by_model},
            )
        )
        .tuples()
        .all()
    )
    assert rows == {by_person: user_id, by_model: None}
    vocabulary = {tag.name: tag for tag in await tags.definitions(target_type=TagTargetType.CONTENT)}
    assert (vocabulary[by_person].description, vocabulary[by_person].count) == (None, 1)
    described = await tags.define(
        TagDefinitionCreate(name=by_model, target_type=TagTargetType.CONTENT, description="Now described."),
        user_id=user_id,
    )
    assert (described.description, described.count) == ("Now described.", 1)
    await tags.update_definition(TagDefinitionUpdate(name=by_person, target_type=TagTargetType.CONTENT, icon="car"))
    with pytest.raises(EntityNotFoundError):
        await tags.update_definition(
            TagDefinitionUpdate(name=IDENTITY_DOCUMENT_TAG, target_type=TagTargetType.CONTENT, icon="car")
        )


def test_tag_names_are_stored_lower_case_with_underscores():
    from cipher.schemas.interaction.tag import TagDefinitionCreate, TagTargetType, tag_name

    assert tag_name("  Boarding Pass ") == "boarding_pass"
    assert tag_name("e-ticket / PDF") == "e_ticket_pdf"
    assert tag_name("Überweisung") == "überweisung"
    created = TagDefinitionCreate(name="Travel  Papers", target_type=TagTargetType.CONTENT, description="Visas.")
    assert created.name == "travel_papers"
    with pytest.raises(ValueError):
        TagDefinitionCreate(name="--", target_type=TagTargetType.CONTENT, description="Nothing.")
