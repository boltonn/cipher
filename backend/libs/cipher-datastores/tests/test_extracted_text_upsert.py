"""Storing texts: one row per distinct text, every copy pointing at it, written in one batch.

Runs against the dev Postgres from `.env` in a rolled-back transaction, on datasets made for it.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest_asyncio
from sqlalchemy import text

from cipher.schemas.content.document import DocumentMetadata
from cipher.schemas.content.email import EmailAddress, EmailMetadata
from cipher.schemas.content.extraction import ExtractedTextCreate, TextExtractor, text_id_for
from cipher.schemas.ingestion.enrichment import FiletypeSelection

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
               VALUES (:id, :dataset_id, 'lunch.eml', 'email', 'eml', :md5, 'message/rfc822', :path,
                       :sha256, 1, 'file:///lunch.eml', :now)"""
        ),
        {
            "id": file_id,
            "path": f"/{file_id}.eml",
            "dataset_id": dataset_id,
            "md5": sha256[:32],
            "sha256": sha256,
            "now": datetime.now(UTC),
        },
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


async def test_scans_without_text_keep_their_own_page_counts(session):
    """Every scan's text is empty before OCR, so they share one text; their pages must not be shared."""
    from cipher.datastores.postgres.repositories.extracted_text import PostgresExtractedTextRepository
    from cipher.datastores.postgres.repositories.file import PostgresFileRepository

    dataset_id = await _dataset(session)
    short, long = await _email_file(session, dataset_id=dataset_id), await _email_file(session, dataset_id=dataset_id)
    await session.execute(
        text("UPDATE file SET filetype = 'pdf', filetype_group = 'document' WHERE id = ANY(:ids)"),
        {"ids": [short, long]},
    )
    files = PostgresFileRepository(session=session)
    before = await files.get_ocr_pages(dataset_id)
    assert (before.scanned, before.unread_pages, before.uncounted_pdfs) == (0, 0, 2)
    await session.execute(
        text("""UPDATE file SET metadata = '{"page_count": 40}' WHERE id = ANY(:ids)"""), {"ids": [short, long]}
    )
    staged = await files.get_ocr_pages(dataset_id)
    assert (staged.scanned, staged.unread_pages, staged.uncounted_pdfs) == (0, 80, 0)

    repo = PostgresExtractedTextRepository(session=session)
    await repo.upsert_many(
        [
            ExtractedTextCreate(
                file_id=file_id,
                content="",
                extractor=TextExtractor.KREUZBERG,
                metadata=DocumentMetadata(filename="scan.pdf", page_count=pages, image_pages=list(range(1, pages + 1))),
            )
            for file_id, pages in ((long, 200), (short, 3))
        ]
    )
    session.expire_all()
    stored = await repo.get_by_file_ids([short, long])
    counts = {
        file_id: text.metadata.page_count
        for file_id, text in stored.items()
        if isinstance(text.metadata, DocumentMetadata)
    }
    assert counts == {short: 3, long: 200}
    after = await files.get_ocr_pages(dataset_id)
    assert (after.scanned, after.pages, after.unread_pages, after.are_images_chosen) == (203, 203, 0, False)
    photos = await files.get_ocr_pages(dataset_id, files=FiletypeSelection(filetype_groups=["image"]))
    assert (photos.scanned, photos.pages) == (0, 0)
