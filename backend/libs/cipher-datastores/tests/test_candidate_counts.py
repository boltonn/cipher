"""Counting what OCR, identity documents and emblems will read, once the steps before them have run.

Runs against the dev Postgres from `.env` in a rolled-back transaction, on a dataset made for it.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest_asyncio
from sqlalchemy import text

from cipher.schemas.ingestion.enrichment import EnrichmentType, FiletypeSelection
from cipher.schemas.ingestion.estimation import candidate_scores
from cipher.schemas.interaction.tag import TagTargetType


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


async def _file(session, *, dataset_id: str, filetype: str, embedding: str | None = None) -> str:
    """A file, its image embedding step in the given state; returns its sha256."""
    file_id, sha256 = str(uuid4()), uuid4().hex * 2
    await session.execute(
        text(
            """INSERT INTO file (id, dataset_id, filename, filetype_group, filetype, md5, mime_type, path,
                                 sha256, size, uri, date_loaded)
               VALUES (:id, :dataset_id, :id, :group, :filetype, :md5, 'x', :id, :sha256, 1, :id, :now)"""
        ),
        {
            "id": file_id,
            "dataset_id": dataset_id,
            "group": "document" if filetype == "pdf" else "image",
            "filetype": filetype,
            "md5": sha256[:32],
            "sha256": sha256,
            "now": datetime.now(UTC),
        },
    )
    if embedding:
        await session.execute(
            text(
                """INSERT INTO enrichment (id, enrichable_type, enrichable_id, enrichment_type, status, retry_count,
                                           date_created, date_updated)
                   VALUES (:id, 'FILE', :file_id, 'IMAGE_EMBEDDING', :status, 0, now(), now())"""
            ),
            {"id": str(uuid4()), "file_id": file_id, "status": embedding},
        )
    return sha256


async def test_candidates_are_counted_once_every_file_has_been_looked_at(session):
    from cipher.datastores.postgres.repositories.file import PostgresFileRepository
    from cipher.datastores.postgres.repositories.tag import PostgresTagRepository

    dataset_id = str(uuid4())
    await session.execute(
        text("INSERT INTO dataset (id, name, date_created, date_last_updated) VALUES (:id, :id, now(), now())"),
        {"id": dataset_id},
    )
    passport = await _file(session, dataset_id=dataset_id, filetype="jpeg", embedding="COMPLETED")
    landscape = await _file(session, dataset_id=dataset_id, filetype="jpeg", embedding="COMPLETED")
    await _file(session, dataset_id=dataset_id, filetype="png", embedding="SKIPPED")  # blank: never scored
    letter = await _file(session, dataset_id=dataset_id, filetype="pdf")
    files = PostgresFileRepository(session=session)

    async def counts(*, is_ocr_left: bool = False, only: str | None = None, **params):
        read = {EnrichmentType.IDENTITY_DOCUMENT: FiletypeSelection(filetypes=[only])} if only else None
        found = await files.count_candidates(
            dataset_id, min_scores=candidate_scores(**params), files=read, is_ocr_left=is_ocr_left
        )
        return found.images_with_text, found.identity_documents, found.emblems

    assert await counts() == (None, None, None)
    assert await counts(only="pdf") == (None, 0, None)

    await PostgresTagRepository(session).replace_scores(
        target_type=TagTargetType.CONTENT,
        target_ids=[passport, landscape],
        scores={
            "has_text": {passport: 0.9, landscape: 0.1},
            "identity_document": {passport: 0.8, landscape: 0.0},
            "emblem": {passport: 0.0, landscape: 0.0},
        },
        model="clip:test",
        replaces="clip:",
    )
    assert await counts() == (1, 1, 0)
    assert await counts(is_ocr_left=True) == (1, None, 0)

    text_id = uuid4().hex * 2
    await session.execute(
        text(
            """INSERT INTO extracted_text (id, content, content_format, extractor, dataset_ids, date_created,
                                           date_last_updated)
               VALUES (:id, 'PASSPORT', 'plain', 'kreuzberg', ARRAY[:dataset_id], now(), now())"""
        ),
        {"id": text_id, "dataset_id": dataset_id},
    )
    await session.execute(
        text("UPDATE file SET text_id = :text_id WHERE sha256 = :sha256"), {"text_id": text_id, "sha256": letter}
    )
    assert await counts() == (1, None, 0)  # a text nobody has checked yet
    assert await counts(only="jpeg") == (1, 1, 0)

    await session.execute(
        text("UPDATE extracted_text SET is_identity_document_candidate = true WHERE id = :id"), {"id": text_id}
    )
    assert await counts() == (1, 2, 0)
    assert await counts(only="pdf") == (1, 1, 0)
    strict = {"params_by_type": {"identity_document": {"clipThreshold": 0.95}, "ocr": {"clipThreshold": 0.95}}}
    assert await counts(**strict) == (0, 1, 0)
