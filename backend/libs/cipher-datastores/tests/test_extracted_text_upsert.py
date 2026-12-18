"""Storing texts: one row per distinct text, every copy pointing at it, written in one batch.

Runs against the dev Postgres from `.env` in a rolled-back transaction, on datasets made for it.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest_asyncio
from sqlalchemy import text

from cipher.schemas.content.email import EmailAddress, EmailMetadata
from cipher.schemas.content.extraction import ExtractedTextCreate, TextExtractor, text_id_for

BODY = "Lunch Friday? The usual place at noon."


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


async def _email_file(session, *, dataset_id: str) -> str:
    file_id, sha256 = str(uuid4()), uuid4().hex * 2
    await session.execute(
        text(
            """INSERT INTO file (id, dataset_id, filename, filetype_group, filetype, md5, mime_type, path,
                                 sha256, size, uri, date_loaded)
               VALUES (:id, :dataset_id, 'lunch.eml', 'email', 'eml', :md5, 'message/rfc822', '/lunch.eml',
                       :sha256, 1, 'file:///lunch.eml', :now)"""
        ),
        {"id": file_id, "dataset_id": dataset_id, "md5": sha256[:32], "sha256": sha256, "now": datetime.now(UTC)},
    )
    return file_id


async def _dataset(session) -> str:
    dataset_id = str(uuid4())
    await session.execute(
        text("INSERT INTO dataset (id, name, date_created, date_last_updated) VALUES (:id, :name, now(), now())"),
        {"id": dataset_id, "name": f"extracted-text-upsert-test-{dataset_id}"},
    )
    return dataset_id


def _email(file_id: str, *, sender: str, recipient: str) -> ExtractedTextCreate:
    return ExtractedTextCreate(
        file_id=file_id,
        content=BODY,
        extractor=TextExtractor.PYPARSE,
        metadata=EmailMetadata.model_validate(
            {"title": "Lunch", "from": EmailAddress(value=sender), "to": [EmailAddress(value=recipient)]}
        ),
    )


async def test_copies_in_two_datasets_share_one_text_and_keep_their_own_headers(session):
    from cipher.datastores.postgres.repositories.extracted_text import PostgresExtractedTextRepository

    inbox, sent = await _dataset(session), await _dataset(session)
    received = await _email_file(session, dataset_id=inbox)
    kept = await _email_file(session, dataset_id=sent)
    repo = PostgresExtractedTextRepository(session=session)

    await repo.upsert_many(
        [
            _email(received, sender="greg.wexley@example.test", recipient="ada.wexley@example.test"),
            _email(kept, sender="greg.wexley@example.test", recipient="ada.wexley@example.test"),
        ]
    )

    text_id = text_id_for(BODY)
    stored = (
        await session.execute(text("SELECT dataset_ids FROM extracted_text WHERE id = :id"), {"id": text_id})
    ).all()
    assert len(stored) == 1 and sorted(stored[0].dataset_ids) == sorted([inbox, sent])
    copies = (
        await session.execute(
            text("SELECT text_id, metadata->'sent_from'->>'value' AS sender FROM file WHERE id IN (:a, :b)"),
            {"a": received, "b": kept},
        )
    ).all()
    assert {copy.text_id for copy in copies} == {text_id}
    assert {copy.sender for copy in copies} == {"greg.wexley@example.test"}


async def test_single_upsert_reads_back_through_its_copy(session):
    from cipher.datastores.postgres.repositories.extracted_text import PostgresExtractedTextRepository

    file_id = await _email_file(session, dataset_id=await _dataset(session))
    stored = await PostgresExtractedTextRepository(session=session).upsert(
        _email(file_id, sender="greg.wexley@example.test", recipient="ada.wexley@example.test")
    )

    assert stored.file_id == file_id and stored.content == BODY
    assert isinstance(stored.metadata, EmailMetadata) and stored.metadata.title == "Lunch"


async def test_reread_of_the_same_words_adds_the_missing_boxes(session):
    from cipher.datastores.postgres.repositories.extracted_text import PostgresExtractedTextRepository
    from cipher.schemas._base.detection import BoundingBox
    from cipher.schemas.content.layout import PageBlock

    file_id = await _email_file(session, dataset_id=await _dataset(session))
    repo = PostgresExtractedTextRepository(session=session)
    read = ExtractedTextCreate(file_id=file_id, content=BODY, extractor=TextExtractor.PYOCR)
    await repo.upsert_many([read])
    block = PageBlock(page=1, text=BODY, box=BoundingBox(xmin=0.1, ymin=0.1, xmax=0.9, ymax=0.2))
    await repo.upsert_many([read.model_copy(update={"layout": [block]})])
    await repo.upsert_many([read])  # a later re-read without boxes keeps them

    layout = (
        await session.execute(text("SELECT layout FROM extracted_text WHERE id = :id"), {"id": text_id_for(BODY)})
    ).scalar()
    assert [item["text"] for item in layout] == [BODY]
