"""Every analytic that finds something can say how much, on any dataset."""

from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from cipher.datastores.postgres.repositories.enrichment_run import PostgresEnrichmentRunRepository
from cipher.datastores.postgres.repositories.step_findings import step_findings
from cipher.schemas.ingestion.enrichment import RESOLUTION_RUN, EnrichmentType
from cipher.schemas.ingestion.run_plan import FindingKind, StepFinding

STEPS = [*(step.value for step in EnrichmentType if step is not EnrichmentType.ARCHIVE_EXTRACTION), RESOLUTION_RUN]


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


async def _dataset(session) -> str:
    dataset_id = str(uuid4())
    await session.execute(
        text("INSERT INTO dataset (id, name, date_created, date_last_updated) VALUES (:id, :name, now(), now())"),
        {"id": dataset_id, "name": f"findings-test-{dataset_id}"},
    )
    return dataset_id


@pytest.mark.parametrize("step_type", STEPS)
async def test_an_empty_dataset_has_none_of_anything(session, step_type):
    found = await step_findings(session, step_type=step_type, dataset_id=await _dataset(session))
    assert found
    assert all(finding.count == 0 and not finding.total for finding in found)


async def test_a_completed_step_keeps_what_it_found(session):
    dataset_id = await _dataset(session)
    for number, content in enumerate(("Meet at the Harbor office", "")):
        text_id, file_id = str(uuid4()), str(uuid4())
        await session.execute(
            text(
                """INSERT INTO extracted_text (id, content, content_format, extractor, dataset_ids, date_created, date_last_updated)
                   VALUES (:id, :content, 'plain', 'pyxberg', ARRAY[:dataset_id], now(), now())"""
            ),
            {"id": text_id, "content": content, "dataset_id": dataset_id},
        )
        await session.execute(
            text(
                """INSERT INTO file (id, dataset_id, filename, filetype_group, filetype, mime_type, path, uri, md5, sha256, size,
                                     text_id, date_created, date_last_updated, date_loaded)
                   VALUES (:id, :dataset_id, :name, 'document', 'pdf', 'application/pdf', :name, :name, :id, :id, 1, :text_id,
                           now(), now(), now())"""
            ),
            {"id": file_id, "dataset_id": dataset_id, "name": f"note-{number}.pdf", "text_id": text_id},
        )
        await session.execute(
            text(
                """INSERT INTO enrichment (id, enrichable_type, enrichable_id, enrichment_type, status, retry_count,
                                           dataset_id, date_created, date_updated)
                   VALUES (:id, 'FILE', :file_id, 'TEXT_EXTRACTION', 'COMPLETED', 0, :dataset_id, now(), now())"""
            ),
            {"id": str(uuid4()), "file_id": file_id, "dataset_id": dataset_id},
        )
    runs = PostgresEnrichmentRunRepository(session=session)
    run_id = await runs.start_run(enrichment_type="text_extraction", dataset_id=dataset_id, device="cpu", unit="file")
    await runs.finish_run(run_id, unit_count=2)

    stored = (
        await session.execute(text("SELECT findings FROM enrichment_run WHERE id = :id"), {"id": run_id})
    ).scalar()
    first = StepFinding.model_validate(stored[0])
    assert (first.kind, first.count, first.total) == (FindingKind.FILES_WITH_TEXT, 1, 2)


async def test_a_table_added_after_the_last_run_is_still_to_be_read(session):
    dataset_id, runs = await _dataset(session), PostgresEnrichmentRunRepository(session=session)
    tables = EnrichmentType.TABLE_EXTRACTION

    async def add_table(loaded: str) -> None:
        await session.execute(
            text(
                f"""INSERT INTO file (id, dataset_id, filename, filetype_group, filetype, mime_type, path, uri, md5, sha256,
                                      size, date_created, date_last_updated, date_loaded)
                    VALUES (:id, :dataset_id, 'a.csv', 'table', 'csv', 'text/csv', :id, :id, :id, :id, 1,
                            now(), now(), now() + interval '{loaded}')"""
            ),
            {"id": str(uuid4()), "dataset_id": dataset_id},
        )

    await add_table("-1 hour")
    assert (await runs.get_sweep_backlogs(dataset_id))[tables].is_new  # never run
    run_id = await runs.start_run(enrichment_type=tables.value, dataset_id=dataset_id, device="na", unit="file")
    await runs.finish_run(run_id, unit_count=1, status="completed", duration_seconds=1)
    assert not (await runs.get_sweep_backlogs(dataset_id))[tables].is_new
    await add_table("1 hour")
    backlog = (await runs.get_sweep_backlogs(dataset_id))[tables]
    assert (backlog.count, backlog.is_new) == (2, True)
