"""Analyst-made groups: one `group` entity + `entity_group` detail + `member_of` edges, in one transaction."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories.entity_name_key import refresh_entity_name_keys
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.group import GroupTable
from cipher.datastores.postgres.utils import normalize_name
from cipher.schemas.graph.entity import Entity
from cipher.schemas.graph.group import GroupCreate
from cipher.schemas.graph.ontology import EntitySource, EntityType, RelationshipSource, RelationshipType


class PostgresGroupRepository:
    """Creates groups people save from the graph; mailing lists come from `extract-relationships`."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_group(self, request: GroupCreate, *, reviewed_by: str | None) -> tuple[Entity, int]:
        """Create the group and its members (people only). Returns the entity and how many members were added.

        `reviewed_by` is the analyst saving it, recorded on each `member_of` edge.
        """
        row = EntityTable(
            dataset_id=request.dataset_id,
            entity_type=EntityType.GROUP,
            display_name=" ".join(request.name.split()),
            display_name_normalized=normalize_name(request.name),
            notes=request.description,
            source=EntitySource.MANUAL,
            is_verified=True,
        )
        self.session.add(row)
        await self.session.flush()
        await refresh_entity_name_keys(
            self.session, entity_id=row.id, entity_type=EntityType.GROUP, display_name=row.display_name, aliases=[]
        )
        self.session.add(
            GroupTable(
                entity_id=row.id,
                dataset_id=request.dataset_id,
                kind=request.kind,
                key=uuid4().hex,
                description=request.description,
            )
        )
        people = (
            await self.session.execute(
                select(EntityTable.id).where(
                    EntityTable.id.in_(request.member_ids), EntityTable.entity_type == EntityType.PERSON
                )
            )
        ).scalars()
        values = [
            {
                "dataset_id": request.dataset_id,
                "src_entity_id": person_id,
                "dst_entity_id": row.id,
                "relationship_type": RelationshipType.MEMBER_OF,
                "directed": True,
                "source": RelationshipSource.MANUAL,
                "attributes": {"evidence": request.evidence},
                "reviewed_by": reviewed_by,
                "date_reviewed": datetime.now(UTC),
            }
            for person_id in people
        ]
        if values:
            await self.session.execute(pg_insert(EntityRelationshipTable).values(values).on_conflict_do_nothing())
        entity = Entity.model_validate(row)
        await self.session.commit()
        return entity, len(values)
