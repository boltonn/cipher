"""A non-admin's lookups use the same indexes as an admin's: see `LEAKPROOF_FUNCTIONS` in tables/access.py."""

import pytest
import pytest_asyncio
from sqlalchemy import text

from cipher.datastores.postgres.tables.access import LEAKPROOF_FUNCTIONS, LEAKPROOF_SQL, MEMBER_ROLE

# Only the indexes under test, so the planner has no other to pick on a table this small.
_TABLE = [
    "CREATE TEMP TABLE lookup (metadata jsonb, name text, dataset_ids text[]) ON COMMIT DROP",
    "CREATE INDEX ON lookup ((metadata->>'message_id')) WHERE metadata ? 'message_id'",
    "CREATE INDEX ON lookup USING gin (name gin_trgm_ops)",
    "CREATE INDEX ON lookup USING gin (lower(metadata->>'title') gin_trgm_ops)",
    "ALTER TABLE lookup ENABLE ROW LEVEL SECURITY",
    f"CREATE POLICY cipher_read ON lookup FOR SELECT TO {MEMBER_ROLE} USING (dataset_ids && cipher_scope())",
    f"GRANT SELECT ON lookup TO {MEMBER_ROLE}",
]


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        for function in LEAKPROOF_FUNCTIONS:  # as after a restore: a dump doesn't carry the marks
            await session.execute(text(f"ALTER FUNCTION {function} NOT LEAKPROOF"))
        for statement in _TABLE:
            await session.execute(text(statement))
        yield session


async def _member_plan(session, query: str) -> str:
    await session.execute(text("SET LOCAL enable_seqscan = off"))
    await session.execute(text(f"SET LOCAL ROLE {MEMBER_ROLE}"))
    plan = "\n".join((await session.scalars(text(f"EXPLAIN (COSTS OFF) {query}"))).all())
    await session.execute(text("RESET ROLE"))
    return plan


@pytest.mark.parametrize(
    ("condition", "looked_up"),
    [
        ("metadata ? 'message_id' AND metadata->>'message_id' = 'x'", "->> 'message_id'"),
        ("name ILIKE '%wexley%'", "~~* '%wexley%'"),
        ("name % 'wexley'", "% 'wexley'"),
        ("lower(metadata->>'title') LIKE '%budget%'", "~~ '%budget%'"),
    ],
)
async def test_a_member_looks_rows_up_by_index(session, condition, looked_up):
    def index_conditions(plan: str) -> str:
        return "\n".join(line for line in plan.splitlines() if "Index Cond" in line)

    assert looked_up not in index_conditions(await _member_plan(session, f"SELECT FROM lookup WHERE {condition}"))
    await session.execute(text(LEAKPROOF_SQL))
    assert looked_up in index_conditions(await _member_plan(session, f"SELECT FROM lookup WHERE {condition}"))


async def test_casts_from_text_stay_unmarked(session):
    """Their errors quote the value, so one marked LEAKPROOF could show a member a hidden row's text."""
    await session.execute(text(LEAKPROOF_SQL))
    marked = await session.scalars(
        text("SELECT proname FROM pg_proc WHERE proleakproof AND proname IN ('timestamptz_in', 'int4in', 'date_in')")
    )
    assert marked.all() == []
