"""An analytic's speed is measured from runs of the same model, whichever the others were."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio

from cipher.datastores.postgres.repositories.enrichment_run import PostgresEnrichmentRunRepository
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.enrichment import EnrichmentTable
from cipher.datastores.postgres.tables.enrichment_run import EnrichmentRunTable
from cipher.schemas.ingestion.enrichment import EnrichableType, EnrichmentType, ProcessingStatus
from cipher.schemas.ingestion.estimation import RunDevice

HERE = f"Test laptop {uuid4()}"
ENTITIES = (EnrichmentType.ENTITY_EXTRACTION, RunDevice.NA)


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


def _run(
    step: str, *, seconds: float, unit: str = "file", units: int = 100, params: dict | None = None
) -> EnrichmentRunTable:
    now = datetime.now(UTC)
    return EnrichmentRunTable(
        enrichment_type=step,
        status="completed",
        computer=HERE,
        unit=unit,
        unit_count=units,
        params=params or {},
        duration_seconds=seconds,
        date_created=now,
        date_started=now,
    )


async def test_runs_with_another_model_are_left_out(session):
    session.add_all(
        [
            _run("entity_extraction", seconds=100),
            _run("entity_extraction", seconds=900, params={"extractor": "gliner"}),
            _run("entity_extraction", seconds=5000, unit="llm_file", params={"extractor": "llm"}),
        ]
    )
    await session.flush()
    runs = PostgresEnrichmentRunRepository(session=session)

    async def seconds(**params) -> float:
        rates = await runs.get_rates(computer=HERE, params_by_type={EnrichmentType.ENTITY_EXTRACTION: params})
        return rates[ENTITIES].seconds_per_unit

    assert await seconds() == await seconds(extractor="nerd") == 1.0
    assert await seconds(extractor="gliner") == 9.0
    assert await seconds(extractor="llm") == 50.0
    assert (await runs.get_rates(computer=HERE))[ENTITIES].seconds_per_unit == 1.0


async def test_small_runs_stop_counting_once_a_large_one_exists(session):
    runs = PostgresEnrichmentRunRepository(session=session)

    async def seconds() -> float:
        return (await runs.get_rates(computer=HERE))[ENTITIES].seconds_per_unit

    session.add(_run("entity_extraction", seconds=100, units=100))
    await session.flush()
    assert await seconds() == 1.0
    session.add(_run("entity_extraction", seconds=100, units=10_000))
    await session.flush()
    assert await seconds() == 0.01
    session.add(_run("entity_extraction", seconds=90, units=1_000))
    await session.flush()
    assert await seconds() == 0.01
    session.add(_run("entity_extraction", seconds=150, units=5_000))
    await session.flush()
    assert await seconds() == pytest.approx(0.02)


async def test_many_short_texts_are_a_small_run(session):
    emails, documents = _run("entity_extraction", seconds=60, units=110), _run("entity_extraction", seconds=20)
    emails.text_bytes, documents.text_bytes = 200_000, 1_000_000
    session.add_all([emails, documents])
    await session.flush()
    rate = (await PostgresEnrichmentRunRepository(session=session).get_rates(computer=HERE))[ENTITIES]
    assert rate.seconds_per_text_byte == pytest.approx(20 / 1_000_000)


async def test_small_runs_still_say_how_long_starting_takes(session):
    small, large = _run("entity_extraction", seconds=100, units=10), _run("entity_extraction", seconds=100, units=1_000)
    small.startup_seconds = 8.0
    session.add_all([small, large])
    await session.flush()
    rate = (await PostgresEnrichmentRunRepository(session=session).get_rates(computer=HERE))[ENTITIES]
    assert (rate.seconds_per_unit, rate.startup_seconds, rate.sample_size) == (0.1, 8.0, 1)


async def test_a_run_in_progress_is_timed_by_what_it_did_since_it_resumed(session):
    now = datetime.now(UTC)
    dataset = DatasetTable(id=str(uuid4()), name=f"pace-{uuid4()}", date_created=now, date_last_updated=now)
    run = EnrichmentRunTable(
        id=str(uuid4()),
        dataset_id=dataset.id,
        enrichment_type="ocr",
        status="running",
        date_created=now - timedelta(hours=2),
        date_started=now - timedelta(seconds=60),
    )
    session.add(dataset)
    await session.flush()
    session.add(run)
    await session.flush()
    before, since = now - timedelta(hours=1), now - timedelta(seconds=5)
    for status, updated in [
        (ProcessingStatus.COMPLETED, before),
        (ProcessingStatus.COMPLETED, since),
        (ProcessingStatus.COMPLETED, since),
        (ProcessingStatus.SKIPPED, since),
        (ProcessingStatus.PROCESSING, since),
    ]:
        session.add(
            EnrichmentTable(
                enrichable_type=EnrichableType.FILE,
                enrichable_id=str(uuid4()),
                enrichment_type=EnrichmentType.OCR,
                status=status,
                run_id=run.id,
                date_updated=updated,
            )
        )
    await session.flush()
    runs = PostgresEnrichmentRunRepository(session=session)
    assert await runs.get_live_paces(dataset.id) == {EnrichmentType.OCR: pytest.approx(20, abs=2)}
    run.date_started = now - timedelta(seconds=3)
    await session.flush()
    assert await runs.get_live_paces(dataset.id) == {}


async def test_events_read_by_the_model_are_timed_apart_from_calendar_files(session):
    session.add_all(
        [
            _run("event_extraction", seconds=1, params={"llm": False}),
            _run("event_extraction", seconds=300, unit="llm_file", params={"llm": True}),
        ]
    )
    await session.flush()
    runs = PostgresEnrichmentRunRepository(session=session)
    key = (EnrichmentType.EVENT_EXTRACTION, RunDevice.NA)
    assert (await runs.get_rates(computer=HERE))[key].seconds_per_unit == 0.01
    with_model = await runs.get_rates(computer=HERE, params_by_type={EnrichmentType.EVENT_EXTRACTION: {"llm": True}})
    assert with_model[key].seconds_per_unit == 3.0


async def test_finds_the_dataset_a_folder_was_read_into(session):
    now = datetime.now(UTC)
    dataset = DatasetTable(id=str(uuid4()), name=f"staged-{uuid4()}", date_created=now, date_last_updated=now)
    session.add(dataset)
    await session.flush()
    folder = f"/drives/{uuid4()}"
    session.add(EnrichmentRunTable(enrichment_type="staging", dataset_id=dataset.id, params={"uri": folder}))
    await session.flush()
    runs = PostgresEnrichmentRunRepository(session=session)
    assert await runs.dataset_staged_from(folder) == dataset.id
    assert await runs.dataset_staged_from(f"{folder}/below") is None


async def test_time_asleep_is_not_time_worked(session):
    """The dates of a run span the hours a laptop was closed; the times given for it don't."""
    runs = PostgresEnrichmentRunRepository(session=session)
    step = _run("ocr", seconds=0)
    step.status, step.date_started = "running", datetime.now(UTC) - timedelta(hours=5)
    session.add(step)
    await session.flush()
    assert await runs.adopt_run(step.id, enrichment_type="ocr", device="cpu", unit="page", startup_seconds=8.0)
    await runs.finish_run(step.id, unit_count=42, duration_seconds=12.5)
    await session.refresh(step)
    assert (step.startup_seconds, step.duration_seconds) == (8.0, 12.5)


@pytest.mark.parametrize(
    ("batches", "startup", "duration"),
    [
        # loads for 5 s, 4 s on a first batch of 100, then 0.5 s for each 50 more
        ([(5, 9, 100), (9, 9.5, 50), (9.5, 10, 50)], 8.0, 2.0),
        ([(5, 9, 20)], 5.0, 5.0),
        ([(0, 1, 50), (1, 2, 50)], 0.0, 10.0),
        # the clock was set forward an hour, then back an hour, between two batches
        ([(5, 9, 100), (9, 3609, 100)], 0.0, 10.0),
        ([(3605, 3609, 100), (3609, 9, 100)], 0.0, 10.0),
    ],
    ids=["warms up", "one batch", "steady", "clock forward", "clock back"],
)
async def test_getting_up_to_speed_is_not_time_per_file(session, batches, startup: float, duration: float):
    """The two always add up to the 10 seconds the run was measured to take."""
    began = datetime.now(UTC) - timedelta(seconds=10)
    run = _run("face_detection", seconds=0, unit="image")
    run.id, run.status, run.date_started = str(uuid4()), "running", began
    session.add(run)
    await session.flush()
    for claimed, done, count in batches:
        session.add_all(
            EnrichmentTable(
                enrichable_type=EnrichableType.FILE,
                enrichable_id=str(uuid4()),
                enrichment_type=EnrichmentType.FACE_DETECTION,
                status=ProcessingStatus.COMPLETED,
                run_id=run.id,
                date_started=began + timedelta(seconds=claimed),
                date_completed=began + timedelta(seconds=done),
            )
            for _ in range(count)
        )
    await session.flush()
    await PostgresEnrichmentRunRepository(session=session).finish_run(run.id, unit_count=200, duration_seconds=10.0)
    assert run.startup_seconds == pytest.approx(startup)
    assert run.duration_seconds == pytest.approx(duration)
