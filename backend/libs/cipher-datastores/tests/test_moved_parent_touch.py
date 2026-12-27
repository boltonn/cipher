"""A mention update marks its old parent changed only when the mention really moved (dev Postgres, rolled back)."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select, update

from cipher.datastores.postgres.repositories.mention import PostgresMentionRepository
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.testing import rolled_back_session
from cipher.schemas.graph.ontology import EntityType


async def test_only_a_real_move_touches_the_old_parent():
    async with rolled_back_session() as session:
        now = datetime.now(UTC)
        dataset_id = str(uuid4())
        session.add(
            DatasetTable(id=dataset_id, name=f"moved-touch-test-{dataset_id}", date_created=now, date_last_updated=now)
        )
        first, second = str(uuid4()), str(uuid4())
        for entity_id in (first, second):
            session.add(EntityTable(id=entity_id, entity_type=EntityType.PERSON, display_name="Greg Wexley"))
        await session.flush()
        mention_ids = [str(uuid4()), str(uuid4())]
        for mention_id in mention_ids:
            session.add(
                MentionTable(
                    id=mention_id,
                    dataset_ids=[dataset_id],
                    mentioned_type="EXTRACTED_TEXT",
                    mentioned_id=str(uuid4()),
                    surface_text="Greg Wexley",
                    normalized_value="greg wexley",
                    entity_attribute="name",
                    entity_id=first,
                    extractor="nerd",
                )
            )
        await session.flush()

        async def touched() -> datetime:
            return (await session.execute(select(EntityTable.date_updated).where(EntityTable.id == first))).scalar_one()

        before = await touched()
        await session.execute(update(MentionTable).where(MentionTable.id == mention_ids[0]).values(entity_id=first))
        assert await touched() == before

        moved = await PostgresMentionRepository(session=session).attach_pairs(
            [(mention_ids[0], second), (mention_ids[1], first)]
        )
        assert moved == 2
        assert await touched() > before
        rows = await session.execute(
            select(MentionTable.id, MentionTable.entity_id).where(MentionTable.id.in_(mention_ids))
        )
        owners = {mention_id: entity_id for mention_id, entity_id in rows.all()}
        assert owners == {mention_ids[0]: second, mention_ids[1]: first}
