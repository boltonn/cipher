"""Only real decisions block a merge suggestion (dev Postgres, rolled back)."""

from datetime import UTC, datetime
from uuid import uuid4

from cipher.datastores.postgres.repositories.entity_match import PostgresEntityMatchRepository
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_match import EntityMatchTable
from cipher.datastores.postgres.testing import rolled_back_session
from cipher.schemas.graph.entity_match import DecisionSource, EntityMatchMethod, EntityMatchStatus
from cipher.schemas.graph.ontology import EntityType


async def test_a_suggestion_closed_by_the_sweep_does_not_block_but_an_analysts_rejection_does():
    async with rolled_back_session() as session:
        now = datetime.now(UTC)
        dataset_id = str(uuid4())
        session.add(
            DatasetTable(id=dataset_id, name=f"reject-test-{dataset_id}", date_created=now, date_last_updated=now)
        )
        stub, closed, declined = str(uuid4()), str(uuid4()), str(uuid4())
        for entity_id, name in ((stub, "Thomas Quincy Wexley"), (closed, "Thomas Wexley"), (declined, "Tom Wexley")):
            session.add(EntityTable(id=entity_id, entity_type=EntityType.PERSON, display_name=name))
        await session.flush()
        for entity_id, source in ((closed, DecisionSource.RECONCILE), (declined, DecisionSource.ANALYST)):
            session.add(
                EntityMatchTable(
                    id=str(uuid4()),
                    dataset_id=dataset_id,
                    entity_id=entity_id,
                    normalized_value="thomas quincy wexley",
                    similarity_score=0.9,
                    match_method=EntityMatchMethod.NAME_STRUCTURE,
                    status=EntityMatchStatus.REJECTED,
                    decision_source=source,
                    date_created=now,
                )
            )
        await session.flush()
        rejected = await PostgresEntityMatchRepository(session=session).rejected_merge_targets(
            dataset_id=dataset_id, provisional_entity_id=stub, normalized_name="thomas quincy wexley"
        )
        assert rejected == {declined}
