"""Changing an auto-created entity's type carries through to its links and suggestions (dev Postgres, rolled back)."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select, text

from cipher.datastores.postgres.repositories.entity import PostgresEntityRepository
from cipher.datastores.postgres.repositories.entity_name_key import refresh_entity_name_keys
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_match import EntityMatchTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.entity_relationship_candidate import EntityRelationshipCandidateTable
from cipher.datastores.postgres.testing import rolled_back_session
from cipher.datastores.postgres.utils import normalize_name
from cipher.orchestration.resolve_entities import (
    _dissolve_wrong_type_entities,
    _name_types,
    _NameTags,
    suggest_merges_for_entity,
)
from cipher.schemas.graph.entity_match import EntityMatchMethod, EntityMatchStatus
from cipher.schemas.graph.ontology import EntityType, RelationshipSource, RelationshipType


async def test_retyping_an_organization_to_a_person_carries_through_and_lasts():
    async with rolled_back_session() as session:
        await session.execute(text("SET LOCAL lock_timeout = '10s'"))
        dataset_id = str(uuid4())
        now = datetime.now(UTC)
        session.add(
            DatasetTable(id=dataset_id, name=f"retype test {dataset_id}", date_created=now, date_last_updated=now)
        )
        await session.flush()
        names = {
            "greg": ("Greg Wexley", EntityType.ORGANIZATION),
            "greg_c": ("Greg Cornelius Wexley", EntityType.PERSON),
            "firm": ("Wexley Quillfield", EntityType.ORGANIZATION),
            "ida": ("Ida Quillfield", EntityType.PERSON),
        }
        ids = {key: str(uuid4()) for key in names}
        for key, (name, kind) in names.items():
            session.add(
                EntityTable(
                    id=ids[key],
                    entity_type=kind,
                    display_name=name,
                    display_name_normalized=normalize_name(name),
                    is_provisional=True,
                    dataset_ids=[dataset_id],
                )
            )
        await session.flush()
        for key, (name, kind) in names.items():
            await refresh_entity_name_keys(session, entity_id=ids[key], entity_type=kind, display_name=name, aliases=[])
        session.add(
            EntityRelationshipTable(
                src_entity_id=ids["ida"],
                dst_entity_id=ids["greg"],
                relationship_type=RelationshipType.MEMBER_OF,
                directed=True,
                source=RelationshipSource.EXTRACTION,
                attributes={},
                dataset_ids=[dataset_id],
            )
        )
        session.add(
            EntityRelationshipCandidateTable(
                dataset_id=dataset_id,
                src_entity_id=ids["ida"],
                dst_entity_id=ids["greg"],
                relationship_type=RelationshipType.MEMBER_OF,
                confidence=0.5,
            )
        )
        session.add(
            EntityMatchTable(
                dataset_id=dataset_id,
                entity_id=ids["greg"],
                provisional_entity_id=ids["firm"],
                similarity_score=0.6,
                match_method=EntityMatchMethod.NAME_FUZZY,
                status=EntityMatchStatus.PENDING,
            )
        )
        await session.commit()

        counts = await PostgresEntityRepository(session=session).retype_entity(ids["greg"], EntityType.PERSON)
        assert counts == {"mentions": 0, "edges_removed": 1}
        in_dataset = EntityRelationshipCandidateTable.dataset_id == dataset_id
        assert (await session.scalars(select(EntityRelationshipCandidateTable.id).where(in_dataset))).all() == []

        await suggest_merges_for_entity(session, ids["greg"])
        pairs = await session.execute(
            select(EntityMatchTable.entity_id, EntityMatchTable.provisional_entity_id).where(
                EntityMatchTable.dataset_id == dataset_id
            )
        )
        assert [set(pair) for pair in pairs] == [{ids["greg"], ids["greg_c"]}]

        # a later run would call the name an organization on its tags alone
        tags = [_NameTags("greg wexley", ["Greg Wexley Inc"], 0, 9)]
        decided, _ = await _name_types(session, dataset_id, tags, frozenset())
        assert decided == {"greg wexley": EntityType.PERSON}
        assert await _dissolve_wrong_type_entities(session, dataset_id, decided) == 0
