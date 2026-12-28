"""A computer counts as checked once a check ran to its end there."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
import pytest_asyncio

from cipher.datastores.postgres.repositories.dataset import PostgresDatasetRepository
from cipher.datastores.postgres.repositories.enrichment_run import PostgresEnrichmentRunRepository
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.enrichment_run import EnrichmentRunTable
from cipher.schemas.ingestion.start import COMPUTER_CHECK_NOTE


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (["completed", "completed"], True),
        (["completed", "failed", "cancelled"], True),
        (["completed", "cancelled"], False),
        (["failed", "cancelled"], False),
        (["completed", "queued"], False),
        (["completed", "running"], False),
    ],
)
async def test_only_a_finished_check_counts(session, statuses: list[str], expected: bool):
    note, plan_id = f"check-{uuid4()}", str(uuid4())
    steps = ["text_extraction", "ocr", "text_embedding"]
    for step, status in zip(steps, statuses, strict=False):
        session.add(
            EnrichmentRunTable(
                plan_id=plan_id,
                note=note,
                enrichment_type=step,
                status=status,
                computer=None if status == "cancelled" else "Test laptop",
                date_created=datetime.now(UTC),
                date_started=datetime.now(UTC),
            )
        )
    await session.flush()
    runs = PostgresEnrichmentRunRepository(session=session)
    assert await runs.is_timed(computer="Test laptop", note=note) is expected
    assert not await runs.is_timed(computer="Other laptop", note=note)


@pytest.mark.parametrize(
    ("step", "status", "note", "expected"),
    [
        ("image_embedding", "completed", None, True),
        ("image_embedding", "running", None, False),
        ("staging", "completed", None, False),
        ("archive_extraction", "completed", None, False),
        ("text_extraction", "completed", None, True),
        ("image_embedding", "completed", "check", False),
    ],
)
async def test_results_come_from_real_files(session, step: str, status: str, note: str | None, expected: bool):
    runs = PostgresEnrichmentRunRepository(session=session)
    if await runs.has_results(except_note="check"):
        pytest.skip("this database already has results")
    now = datetime.now(UTC)
    dataset = DatasetTable(id=str(uuid4()), name=f"results-{uuid4()}", date_created=now, date_last_updated=now)
    session.add(dataset)
    await session.flush()
    session.add(
        EnrichmentRunTable(
            dataset_id=dataset.id, enrichment_type=step, status=status, note=note, date_created=datetime.now(UTC)
        )
    )
    await session.flush()
    assert await runs.has_results(except_note="check") is expected


@pytest.mark.parametrize(("note", "expected"), [(COMPUTER_CHECK_NOTE, 0), ("Guided start", 1)])
async def test_the_sample_files_are_not_listed_as_a_dataset(session, note: str, expected: int):
    now = datetime.now(UTC)
    dataset = DatasetTable(id=str(uuid4()), name=f"samples-{uuid4()}", date_created=now, date_last_updated=now)
    session.add(dataset)
    await session.flush()
    session.add(
        EnrichmentRunTable(
            dataset_id=dataset.id, enrichment_type="staging", status="running", note=note, date_created=now
        )
    )
    await session.flush()
    found = await PostgresDatasetRepository(session=session).get_datasets({"query": dataset.name})
    assert (found.total, len(found.data)) == (expected, expected)
