"""Moving people's links between organizations in one chart (dev Postgres, rolled back)."""

from uuid import uuid4

from sqlalchemy import select

from cipher.datastores.postgres.repositories.entity import PostgresEntityRepository
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.testing import rolled_back_session
from cipher.schemas.graph.ontology import EntityType, RelationshipSource, RelationshipType


async def test_people_move_within_the_chart_keeping_their_role_and_never_into_another_chart():
    async with rolled_back_session() as session:
        ids = {name: str(uuid4()) for name in ("university", "athletics", "soccer", "elsewhere", "greg", "zoe", "ida")}
        names = {
            "university": "Tallowmere University",
            "athletics": "Tallowmere Athletics",
            "soccer": "Tallowmere Mens Soccer",
            "elsewhere": "Quillfeather Bank",
            "greg": "Greg Wexley",
            "zoe": "Zoe Wexley",
            "ida": "Ida Wexley",
        }
        for key, entity_id in ids.items():
            kind = EntityType.PERSON if key in ("greg", "zoe", "ida") else EntityType.ORGANIZATION
            session.add(EntityTable(id=entity_id, entity_type=kind, display_name=names[key]))
        await session.flush()

        def link(src: str, dst: str, kind: RelationshipType, role: str | None = None) -> str:
            link_id = str(uuid4())
            session.add(
                EntityRelationshipTable(
                    id=link_id,
                    src_entity_id=ids[src],
                    dst_entity_id=ids[dst],
                    relationship_type=kind,
                    directed=True,
                    source=RelationshipSource.EXTRACTION,
                    attributes={"role": role} if role else {},
                    dataset_ids=[],
                )
            )
            return link_id

        link("athletics", "university", RelationshipType.SUB_ORG_OF)
        link("soccer", "athletics", RelationshipType.SUB_ORG_OF)
        greg = link("greg", "university", RelationshipType.EMPLOYED_BY, role="Assistant Soccer Coach")
        zoe = link("zoe", "university", RelationshipType.EMPLOYED_BY, role="Coach")
        link("zoe", "soccer", RelationshipType.EMPLOYED_BY, role="Head Coach")
        ida = link("ida", "elsewhere", RelationshipType.EMPLOYED_BY)
        await session.flush()

        result = await PostgresEntityRepository(session=session).move_people(
            [greg, zoe, ida], organization_id=ids["soccer"], reviewed_by=None
        )

        assert result.moved == 2
        assert [(s.relationship_id, s.reason) for s in result.skipped] == [
            (ida, "Its organization is in another chart")
        ]
        moved = await session.get(EntityRelationshipTable, greg)
        assert moved is not None
        await session.refresh(moved)
        assert (moved.dst_entity_id, moved.attributes) == (ids["soccer"], {"role": "Assistant Soccer Coach"})
        zoes = (
            (
                await session.execute(
                    select(EntityRelationshipTable).where(
                        EntityRelationshipTable.src_entity_id == ids["zoe"],
                        EntityRelationshipTable.relationship_type == RelationshipType.EMPLOYED_BY,
                    )
                )
            )
            .scalars()
            .all()
        )
        assert [(z.dst_entity_id, z.attributes) for z in zoes] == [(ids["soccer"], {"role": "Head Coach"})]
