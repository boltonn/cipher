"""Groups made in the app: one `group` entity + `entity_group` detail + its selector + `member_of` edges, in one transaction."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.group import GroupRepository
from cipher.datastores.postgres.repositories.entity_name_key import refresh_entity_name_keys
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.group import GroupTable
from cipher.datastores.postgres.tables.selector import SelectorTable
from cipher.datastores.postgres.utils import normalize_name
from cipher.schemas._base.exceptions import EntityAlreadyExistsError
from cipher.schemas.graph.entity import Entity
from cipher.schemas.graph.group import GroupCreate, GroupKind, check_member
from cipher.schemas.graph.ontology import EntitySource, EntityType, RelationshipSource, RelationshipType


class PostgresGroupRepository(GroupRepository):
    """Creates groups people save from the graph; mailing lists come from `extract-relationships`."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def kind_of(self, entity_id: str) -> GroupKind | None:
        """The kind of the group `entity_id`; None when it isn't a group with a detail row."""
        return await self.session.scalar(select(GroupTable.kind).where(GroupTable.entity_id == entity_id))

    async def check_member(self, *, relationship_type: RelationshipType, member: Entity, group: Entity) -> None:
        """Refuse a `member_of` edge into a group whose kind doesn't take this member (a phone in a club).

        Raises:
            ValueError: naming who the group's kind takes.
        """
        if relationship_type != RelationshipType.MEMBER_OF or group.entity_type != EntityType.GROUP:
            return
        if (kind := await self.kind_of(group.id)) is not None:
            check_member(kind=kind, entity_type=member.entity_type, selector_type=member.selector_type)

    async def create_group(
        self,
        request: GroupCreate,
        *,
        reviewed_by: str | None,
        key: str | None = None,
        platform: str | None = None,
        selector_id: str | None = None,
    ) -> tuple[Entity, int]:
        """Create the group, link its own selector, and add the members its kind takes.

        Args:
            request: The kind's create model; its `member_types` decide which of `member_ids` join.
            reviewed_by: The analyst saving it, recorded on every edge.
            key: What identifies it in the data (its address, chat id); a uuid when None.
            platform: email, telegram, ...
            selector_id: The group's own address or handle, linked by `has_selector`.

        Returns:
            The entity and how many members were added.

        Raises:
            EntityAlreadyExistsError: a group of this kind with this key already exists.
        """
        row = EntityTable(
            dataset_ids=[request.dataset_id],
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
        created = await self.session.scalar(
            pg_insert(GroupTable)
            .values(
                entity_id=row.id,
                dataset_ids=[request.dataset_id],
                kind=request.kind,
                key=key or uuid4().hex,
                platform=platform,
                description=request.description,
            )
            .on_conflict_do_nothing()
            .returning(GroupTable.entity_id)
        )
        if created is None:
            raise EntityAlreadyExistsError("Group", "key", key or request.name)
        candidates = (
            await self.session.execute(
                select(EntityTable.id, EntityTable.entity_type, SelectorTable.selector_type)
                .outerjoin(SelectorTable, SelectorTable.entity_id == EntityTable.id)
                .where(EntityTable.id.in_(request.member_ids))
            )
        ).all()
        member_ids = [
            entity_id
            for entity_id, entity_type, selector_type in candidates
            if request.member_types.allows(entity_type=entity_type, selector_type=selector_type)
        ]
        edge = {
            "dataset_ids": [request.dataset_id],
            "directed": True,
            "source": RelationshipSource.MANUAL,
            "reviewed_by": reviewed_by,
            "date_reviewed": datetime.now(UTC),
        }
        values = [
            {
                **edge,
                "src_entity_id": member_id,
                "dst_entity_id": row.id,
                "relationship_type": RelationshipType.MEMBER_OF,
                "attributes": {"evidence": request.evidence},
            }
            for member_id in member_ids
        ]
        if selector_id:
            values.append(
                {
                    **edge,
                    "src_entity_id": row.id,
                    "dst_entity_id": selector_id,
                    "relationship_type": RelationshipType.HAS_SELECTOR,
                    "attributes": {},
                }
            )
        if values:
            await self.session.execute(pg_insert(EntityRelationshipTable).values(values).on_conflict_do_nothing())
        entity = Entity.model_validate(row)
        await self.session.flush()
        return entity, len(member_ids)
