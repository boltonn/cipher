"""Every Elasticsearch index's sync queries are valid SQL against the current Postgres schema.

A full rebuild only runs `all_ids_sql`; the incremental `changed_sql` and per-dataset queries run on every
ordinary `cipher sync-search`, so a column a schema change removed breaks them silently until then.
"""

from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import text

from cipher.datastores.elasticsearch.projections import PROJECTIONS


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


def _queries() -> list[tuple[str, str, dict]]:
    since = {"since": datetime.now(UTC)}
    cases = []
    for name, projection in PROJECTIONS.items():
        cases.append((f"{name} all", projection.all_ids_sql, {}))
        cases += [(f"{name} changed[{i}]", sql, since) for i, sql in enumerate(projection.changed_sql)]
        if projection.dataset_ids_sql is not None:
            cases.append((f"{name} dataset", projection.dataset_ids_sql, {"dataset_id": "none"}))
    return cases


@pytest.mark.asyncio
@pytest.mark.parametrize(("label", "sql", "params"), _queries(), ids=[case[0] for case in _queries()])
async def test_sync_query_plans(session, label: str, sql: str, params: dict) -> None:
    await session.execute(text(f"EXPLAIN {sql}"), params)
