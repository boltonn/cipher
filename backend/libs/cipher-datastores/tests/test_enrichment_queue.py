"""Queueing a step for a dataset with more files than one query can take parameters (32,767)."""

from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from cipher.datastores.postgres.repositories.enrichment import PostgresEnrichmentRepository
from cipher.schemas.ingestion.enrichment import EnrichmentType

FILES = 33_000


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


@pytest_asyncio.fixture
async def dataset_id(session) -> str:
    dataset_id = str(uuid4())
    await session.execute(
        text("INSERT INTO dataset (id, name, date_created, date_last_updated) VALUES (:id, :name, now(), now())"),
        {"id": dataset_id, "name": f"queue-test-{dataset_id}"},
    )
    await session.execute(
        text(
            """INSERT INTO file (id, dataset_id, filename, filetype_group, filetype, md5, mime_type, path,
                                 sha256, size, uri, date_loaded, is_encrypted)
               SELECT gen_random_uuid()::text, :id, 'mail.eml', 'email', 'eml', md5(n::text), 'message/rfc822',
                      '/' || n, 'queue-test-' || n, 1, 'file:///mail.eml', now(), n = 1
               FROM generate_series(1, :files) n"""
        ),
        {"id": dataset_id, "files": FILES},
    )
    return dataset_id


@pytest.mark.parametrize("method", ["queue_enrichments_by_filter", "queue_text_readers"])
async def test_queues_every_file_once(session, dataset_id: str, method: str):
    queue = getattr(PostgresEnrichmentRepository(session=session), method)
    step = {"dataset_id": dataset_id, "enrichment_type": EnrichmentType.SELECTOR_EXTRACTION, "filetype_group": "email"}

    assert await queue(**step) == FILES
    assert await queue(**step) == 0

    statuses = await session.execute(
        text(
            """SELECT e.status, count(*) FROM enrichment e JOIN file f ON f.id = e.enrichable_id
               WHERE f.dataset_id = :id AND e.dataset_id = f.dataset_id GROUP BY 1"""
        ),
        {"id": dataset_id},
    )
    assert dict(statuses.tuples().all()) == {"PENDING": FILES - 1, "SKIPPED": 1}
