"""Auto-created entities an analyst's edit left with no mentions go: nothing in the data names them any more."""

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.tables.emblem import EmblemTable
from cipher.datastores.postgres.tables.entity import EntityTable, is_canonical_entity
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.utils import any_of
from cipher.schemas.graph.ontology import EntitySource, EntityType, RelationshipSource
from cipher.schemas.identity.face import FaceAssignmentMethod
from cipher.schemas.interaction.tag import TagTargetType


async def drop_emptied_entities(session: AsyncSession, entity_ids: list[str | None]) -> list[str]:
    """Delete those of `entity_ids` the resolver made that no mention names any more. Caller commits.

    Kept: anything a person touched -- verified, analyst-named or analyst-made, a person/place bridge (canonical),
    a selector, or one with an analyst-made link or an emblem an analyst assigned. Returns the ids deleted.
    """
    ids = [entity_id for entity_id in set(entity_ids) if entity_id]
    if not ids:
        return []
    deleted = list(
        (
            await session.execute(
                delete(EntityTable)
                .where(
                    any_of(EntityTable.id, ids),
                    ~is_canonical_entity(),
                    ~EntityTable.is_verified,
                    ~EntityTable.is_display_name_set,
                    EntityTable.source != EntitySource.MANUAL,
                    EntityTable.entity_type != EntityType.SELECTOR,
                    ~select(MentionTable.id).where(MentionTable.entity_id == EntityTable.id).exists(),
                    ~select(EntityRelationshipTable.id)
                    .where(
                        or_(
                            EntityRelationshipTable.src_entity_id == EntityTable.id,
                            EntityRelationshipTable.dst_entity_id == EntityTable.id,
                        ),
                        EntityRelationshipTable.source == RelationshipSource.MANUAL,
                    )
                    .exists(),
                    ~select(EmblemTable.id)
                    .where(
                        EmblemTable.entity_id == EntityTable.id,
                        EmblemTable.assignment_method == FaceAssignmentMethod.MANUAL,
                    )
                    .exists(),
                )
                .returning(EntityTable.id)
            )
        ).scalars()
    )
    if deleted:
        await PostgresTagRepository(session).delete_for_targets(target_type=TagTargetType.ENTITY, target_ids=deleted)
    return deleted
