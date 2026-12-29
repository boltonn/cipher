"""Resuming a paused plan queues what it hadn't finished, and leaves what it had alone."""

from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from cipher.datastores.postgres.repositories.enrichment import PostgresEnrichmentRepository
from cipher.datastores.postgres.repositories.enrichment_run import PostgresEnrichmentRunRepository
from cipher.datastores.postgres.tables.enrichment import EnrichmentTable
from cipher.schemas.ingestion.enrichment import EnrichableType, EnrichmentType, ProcessingStatus

STATUSES = {
    "staging": "completed",
    "text_extraction": "cancelled",
    "ocr": "stopped",
    "text_embedding": "failed",
    "face_detection": "running",
}


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


async def _add_plan(session, statuses: dict[str, str], *, dataset_id: str) -> str:
    """A plan whose steps ended with these statuses."""
    plan_id = await PostgresEnrichmentRunRepository(session=session).create_plan(
        dataset_id=dataset_id,
        steps=[
            {"step_type": step_type, "parameters": {}, "pool": "cpu", "services": [], "depends_on": [], "position": at}
            for at, step_type in enumerate(statuses)
        ],
        note=None,
        queued_by=None,
        approved_on={},
    )
    for step_type, status in statuses.items():
        await session.execute(
            text(
                """UPDATE enrichment_run SET status = :status
                   WHERE plan_id = :plan_id AND enrichment_type = :step AND status = 'queued'"""
            ),
            {"status": status, "plan_id": plan_id, "step": step_type},
        )
    return plan_id


@pytest_asyncio.fixture
async def dataset_id(session) -> str:
    dataset_id = str(uuid4())
    await session.execute(
        text("INSERT INTO dataset (id, name, date_created, date_last_updated) VALUES (:id, :name, now(), now())"),
        {"id": dataset_id, "name": f"requeue-test-{dataset_id}"},
    )
    return dataset_id


@pytest_asyncio.fixture
async def user_id(session) -> str:
    user_id = str(uuid4())
    await session.execute(
        text(
            """INSERT INTO "user" (id, name, email, is_admin, date_created, date_updated)
               VALUES (:id, 'Requeue Tester', :email, true, now(), now())"""
        ),
        {"id": user_id, "email": f"{user_id}@example.com"},
    )
    return user_id


async def _statuses(session, plan_id: str) -> dict[str, list[str]]:
    rows = await session.execute(
        text(
            """SELECT enrichment_type, array_agg(status::text ORDER BY date_created) FROM enrichment_run
               WHERE plan_id = :plan_id GROUP BY enrichment_type"""
        ),
        {"plan_id": plan_id},
    )
    return {step_type: statuses for step_type, statuses in rows}


@pytest.mark.asyncio
async def test_resuming_queues_only_what_did_not_complete(session, dataset_id, user_id):
    plan_id = await _add_plan(session, STATUSES, dataset_id=dataset_id)
    runs = PostgresEnrichmentRunRepository(session=session)

    assert await runs.requeue(plan_id=plan_id, queued_by=user_id, approved_on={}) == 3
    assert await _statuses(session, plan_id) == {
        "staging": ["completed"],
        "text_extraction": ["queued"],
        "ocr": ["queued"],
        "text_embedding": ["queued"],
        "face_detection": ["running"],
    }


@pytest.mark.asyncio
async def test_a_step_another_computer_completed_is_not_queued_again(session, dataset_id, user_id):
    plan_id = await _add_plan(session, STATUSES, dataset_id=dataset_id)
    joined = await _add_plan(session, {"ocr": "completed"}, dataset_id=dataset_id)
    await session.execute(
        text("UPDATE enrichment_run SET plan_id = :plan_id WHERE plan_id = :joined"),
        {"plan_id": plan_id, "joined": joined},
    )
    runs = PostgresEnrichmentRunRepository(session=session)

    assert await runs.requeue(plan_id=plan_id, queued_by=user_id, approved_on={}) == 2
    assert (await _statuses(session, plan_id))["ocr"] == ["stopped", "completed"]


async def test_what_ran_without_a_failed_step_runs_again_after_it(session, dataset_id, user_id):
    plan_id = await _add_plan(
        session,
        {"selector_extraction": "completed", "plate_detection": "failed", "entity_resolution": "completed"},
        dataset_id=dataset_id,
    )
    await session.execute(
        text(
            """UPDATE enrichment_run SET depends_on = '{selector_extraction,plate_detection}'
               WHERE plan_id = :plan_id AND enrichment_type = 'entity_resolution'"""
        ),
        {"plan_id": plan_id},
    )
    runs = PostgresEnrichmentRunRepository(session=session)

    assert await runs.requeue(plan_id=plan_id, queued_by=user_id, approved_on={}) == 2
    assert await _statuses(session, plan_id) == {
        "selector_extraction": ["completed"],
        "plate_detection": ["queued"],
        "entity_resolution": ["queued"],
    }


async def test_files_it_was_reading_when_paused_are_read_after_all(session, dataset_id):
    """Resumed, a step keeps its run id and is alive again: its claims from before must not look like its own."""
    plan_id = await _add_plan(session, {"ocr": "running", "text_embedding": "running"}, dataset_id=dataset_id)
    await session.execute(
        text("UPDATE enrichment_run SET date_heartbeat = now() WHERE plan_id = :plan_id"), {"plan_id": plan_id}
    )
    rows = await session.execute(
        text("SELECT enrichment_type, id FROM enrichment_run WHERE plan_id = :plan_id"), {"plan_id": plan_id}
    )
    run_ids = dict(rows.all())
    claims = {
        step: EnrichmentTable(
            enrichable_type=EnrichableType.FILE,
            enrichable_id=str(uuid4()),
            enrichment_type=EnrichmentType.OCR,
            status=ProcessingStatus.PROCESSING,
            run_id=run_id,
        )
        for step, run_id in run_ids.items()
    }
    session.add_all(claims.values())
    await session.flush()

    await PostgresEnrichmentRepository(session=session).reset_stuck_enrichments(
        enrichment_type=EnrichmentType.OCR, starting_run_id=run_ids["ocr"]
    )
    for claim in claims.values():
        await session.refresh(claim)
    assert claims["ocr"].status is ProcessingStatus.PENDING
    assert claims["text_embedding"].status is ProcessingStatus.PROCESSING  # held by another run still at work
