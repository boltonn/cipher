"""On a GPU the local LLM shares, steps calling the LLM wait for gpu steps that are ready to start."""

from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from cipher.datastores.postgres.repositories.enrichment_run import PostgresEnrichmentRunRepository


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


async def _dataset(session) -> str:
    dataset_id = str(uuid4())
    await session.execute(
        text("INSERT INTO dataset (id, name, date_created, date_last_updated) VALUES (:id, :name, now(), now())"),
        {"id": dataset_id, "name": f"claim-test-{dataset_id}"},
    )
    return dataset_id


async def _queue(session, *, gpu_waits_for: str) -> None:
    """A summary step and a gpu step, first in line, after a completed and a failed step."""
    dataset_id = await _dataset(session)
    steps = [
        ("text_extraction", "cpu", [], []),
        ("language_detection", "cpu", [], []),
        ("text_summarization", "cpu", ["llm"], ["text_extraction"]),
        ("image_embedding", "gpu", [], [gpu_waits_for]),
    ]
    plan_id = await PostgresEnrichmentRunRepository(session=session).create_plan(
        dataset_id=dataset_id,
        steps=[
            {
                "step_type": step_type,
                "parameters": {},
                "pool": pool,
                "services": services,
                "depends_on": depends_on,
                "position": position,
            }
            for position, (step_type, pool, services, depends_on) in enumerate(steps)
        ],
        note=None,
        queued_by=None,
        approved_on={},
    )
    await session.execute(
        text(
            """UPDATE enrichment_run SET date_approved = '2000-01-01', status = CASE enrichment_type
                 WHEN 'text_extraction' THEN 'completed' WHEN 'language_detection' THEN 'failed' ELSE status END
               WHERE plan_id = :plan_id"""
        ),
        {"plan_id": plan_id},
    )


async def _claim(session, *, pool: str, is_gpu_shared: bool) -> str | None:
    row = await PostgresEnrichmentRunRepository(session=session).claim_next(
        pool=pool, worker="test-host:1", caps={}, ran_on={}, is_gpu_shared=is_gpu_shared
    )
    if row is None:
        return None
    await session.refresh(row)
    return row.enrichment_type


async def test_llm_step_waits_for_a_ready_gpu_step(session):
    await _queue(session, gpu_waits_for="text_extraction")

    assert await _claim(session, pool="cpu", is_gpu_shared=True) != "text_summarization"
    assert await _claim(session, pool="gpu", is_gpu_shared=True) == "image_embedding"


@pytest.mark.parametrize(("gpu_waits_for", "is_gpu_shared"), [("language_detection", True), ("text_extraction", False)])
async def test_llm_step_starts_when_no_gpu_step_can_or_the_gpu_is_separate(session, gpu_waits_for, is_gpu_shared):
    await _queue(session, gpu_waits_for=gpu_waits_for)

    assert await _claim(session, pool="cpu", is_gpu_shared=is_gpu_shared) == "text_summarization"
