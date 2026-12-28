"""Lists as long as a whole dataset: asyncpg caps a statement at 32,767 parameters."""

from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from cipher.datastores.postgres.repositories.extracted_text import PostgresExtractedTextRepository
from cipher.datastores.postgres.repositories.file import PostgresFileRepository
from cipher.datastores.postgres.repositories.image import PostgresImageRepository, datasets_by_sha256
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.tables.entity_match import EntityMatchTable
from cipher.datastores.postgres.tables.tag import TagTable
from cipher.datastores.postgres.utils import row_batches
from cipher.schemas.interaction.tag import HAS_TEXT_TAG, TagTargetType


@pytest_asyncio.fixture
async def session():
    from cipher.datastores.postgres.testing import rolled_back_session

    async with rolled_back_session() as session:
        yield session


def test_batches_stay_under_the_parameter_cap():
    columns = len(EntityMatchTable.__table__.columns)
    rows = [{"a": i, "b": i, "c": i} for i in range(25_000)]
    batches = list(row_batches(EntityMatchTable, rows))
    assert all(len(batch) * columns <= 32_767 for batch in batches)
    assert [row for batch in batches for row in batch] == rows


def test_no_rows_no_batches():
    assert list(row_batches(EntityMatchTable, [])) == []


@pytest.mark.parametrize(
    "look_up",
    [
        lambda session, ids: PostgresImageRepository(session=session).get_embeddings(ids),
        lambda session, ids: PostgresExtractedTextRepository(session=session).get_text_ids(ids),
        lambda session, ids: PostgresFileRepository(session=session).text_sources(sha256s=ids),
        lambda session, ids: datasets_by_sha256(session, ids),
    ],
    ids=["image embeddings", "texts", "text sources", "datasets"],
)
async def test_look_ups_take_a_whole_dataset(session, look_up):
    assert await look_up(session, [uuid4().hex for _ in range(40_000)]) == {}


async def test_a_whole_dataset_is_scored_at_once(session):
    model = f"clip:{uuid4()}"
    await PostgresTagRepository(session).score(
        target_type=TagTargetType.CONTENT,
        tag=HAS_TEXT_TAG,
        scores={uuid4().hex: 0.5 for _ in range(9_000)},
        model=model,
    )
    saved = await session.scalar(select(func.count()).select_from(TagTable).where(TagTable.source_name == model))
    assert saved == 9_000
