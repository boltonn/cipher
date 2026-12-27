"""The search filter counts come from the dataset profile while no step has changed the dataset since."""

import json
from uuid import uuid4

import pytest_asyncio
from sqlalchemy import text

from cipher.datastores.postgres.search_facets import FacetKind, precounted_search_facets

STORED = {"source_tags": [{"value": "inbox", "file_count": 3}, {"value": "spam", "file_count": 1}]}


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


async def _dataset(session, *, profiled_minutes_ago: int | None) -> str:
    dataset_id = str(uuid4())
    await session.execute(
        text("INSERT INTO dataset (id, name, date_created, date_last_updated) VALUES (:id, :name, now(), now())"),
        {"id": dataset_id, "name": f"facets-test-{dataset_id}"},
    )
    if profiled_minutes_ago is not None:
        await session.execute(
            text(
                """INSERT INTO dataset_profile (dataset_id, profile_version, file_count, chunk_count,
                       filetype_group_counts, language_counts, date_histogram, top_people_orgs, top_selectors,
                       top_places, top_correspondents, image_sample_ids, search_facets, date_computed)
                   VALUES (:id, 1, 0, 0, '{}', '{}', '[]', '[]', '[]', '[]', '[]', '[]', cast(:facets AS jsonb),
                           now() - make_interval(mins => :ago))"""
            ),
            {"id": dataset_id, "facets": json.dumps(STORED), "ago": profiled_minutes_ago},
        )
    return dataset_id


async def _run(session, *, dataset_id: str, status: str, started_minutes_ago: int, completed_minutes_ago: int | None):
    await session.execute(
        text(
            """INSERT INTO enrichment_run (id, enrichment_type, dataset_id, device, unit, unit_count, params, status,
                                           date_created, date_started, date_completed)
               VALUES (:id, 'entity_extraction', :dataset_id, 'cpu', 'file', 0, '{}', :status, now(),
                       now() - make_interval(mins => :started), now() - make_interval(mins => cast(:completed AS int)))"""
        ),
        {
            "id": str(uuid4()),
            "dataset_id": dataset_id,
            "status": status,
            "started": started_minutes_ago,
            "completed": completed_minutes_ago,
        },
    )


async def _stored(session, dataset_ids: list[str]) -> list[dict] | None:
    return await precounted_search_facets(
        session, dataset_ids=dataset_ids, kind=FacetKind.SOURCE_TAGS, order=lambda facet: -facet["file_count"]
    )


async def test_reads_the_profile_when_no_step_ran_since(session):
    dataset_id = await _dataset(session, profiled_minutes_ago=5)
    await _run(session, dataset_id=dataset_id, status="completed", started_minutes_ago=30, completed_minutes_ago=10)
    await _run(session, dataset_id=dataset_id, status="stopped", started_minutes_ago=60, completed_minutes_ago=None)

    assert await _stored(session, [dataset_id]) == STORED["source_tags"]


async def test_counts_live_after_a_step_or_without_a_profile(session):
    finished_since = await _dataset(session, profiled_minutes_ago=20)
    await _run(session, dataset_id=finished_since, status="completed", started_minutes_ago=30, completed_minutes_ago=10)
    running = await _dataset(session, profiled_minutes_ago=5)
    await _run(session, dataset_id=running, status="running", started_minutes_ago=30, completed_minutes_ago=None)
    unprofiled = await _dataset(session, profiled_minutes_ago=None)

    for dataset_id in (finished_since, running, unprofiled):
        assert await _stored(session, [dataset_id]) is None


async def test_sums_several_datasets(session):
    first = await _dataset(session, profiled_minutes_ago=5)
    second = await _dataset(session, profiled_minutes_ago=5)

    assert await _stored(session, [first, second]) == [
        {"value": "inbox", "file_count": 6},
        {"value": "spam", "file_count": 2},
    ]
