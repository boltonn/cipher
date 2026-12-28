import json
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, NamedTuple

from sqlalchemy import (
    ColumnElement,
    Text,
    and_,
    asc,
    case,
    cast,
    delete,
    desc,
    distinct,
    exists,
    func,
    literal,
    literal_column,
    not_,
    or_,
    select,
    text,
    true,
    union_all,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, array, insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import QueryableAttribute, aliased

from cipher.datastores.base.entity import EntityRepository, Removed, scope_tree
from cipher.datastores.postgres.geo import geom_to_geojson
from cipher.datastores.postgres.lookups import entities_where, selector_counts_query
from cipher.datastores.postgres.repositories._merge import fold_entity
from cipher.datastores.postgres.repositories.entity_evidence import (
    INLINE_RECOUNT_LIMIT,
    refresh_entity_evidence,
    stale_evidence_count,
)
from cipher.datastores.postgres.repositories.entity_name_key import (
    PostgresEntityNameKeyRepository,
    refresh_entity_name_keys,
)
from cipher.datastores.postgres.repositories.location import with_shape
from cipher.datastores.postgres.repositories.mention import (
    first_copy_sql,
    mention_source,
    outside_source_tags_any,
    provenance_case,
    source_sql,
)
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.shared_rows import delete_or_detach
from cipher.datastores.postgres.tables.entity import EntityTable, is_canonical_entity, resolvable_in
from cipher.datastores.postgres.tables.entity_evidence import EntityEvidenceTable
from cipher.datastores.postgres.tables.entity_match import EntityMatchTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.entity_relationship_candidate import EntityRelationshipCandidateTable
from cipher.datastores.postgres.tables.event import EventTable
from cipher.datastores.postgres.tables.face import FaceTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.group import GroupTable
from cipher.datastores.postgres.tables.location import LocationTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.tables.organization import OrganizationTable
from cipher.datastores.postgres.tables.person import PersonTable
from cipher.datastores.postgres.tables.selector import SelectorTable
from cipher.datastores.postgres.tables.vehicle import VehicleTable
from cipher.datastores.postgres.utils import affected_rows, contains_pattern, normalize_name, required, strip_null_bytes
from cipher.names import blocking_keys, entity_keys, is_full_name
from cipher.schemas._base.common import SortOrder
from cipher.schemas._base.exceptions import EntityNotFoundError
from cipher.schemas.graph.entity import (
    NAME_ENTITY_TYPES,
    AttributeFile,
    AttributeValue,
    BreakdownItem,
    Entity,
    EntityAttributeValues,
    EntityBreakdown,
    EntityCreate,
    EntityListItem,
    EntityProfile,
    EntitySearchParameters,
    EntitySearchResult,
    EntitySortField,
    EntitySummary,
    EntityUpdate,
    GrantingDataset,
    MergeSuggestion,
    PaginatedEntitiesResponse,
    PaginatedLinkedSelectorsResponse,
    PaginatedRelatedEntitiesResponse,
    RelatedEntity,
    RelatedEntitySearchParameters,
    RelatedEntitySort,
    RestrictedEvidence,
    RestrictedEvidenceKind,
    SelectorMention,
    SelectorSource,
)
from cipher.schemas.graph.entity_match import DecisionSource, EntityMatchStatus, NameElsewhere
from cipher.schemas.graph.entity_relationship import RelationshipCandidateStatus
from cipher.schemas.graph.entity_resolution import ResolutionCandidate
from cipher.schemas.graph.location import LocationCreate, LocationUpdate
from cipher.schemas.graph.mention import HIDEABLE_SOURCE_TAGS, Mention, MentionProvenance
from cipher.schemas.graph.ontology import (
    LOW_SIGNAL_RELATIONSHIPS,
    ONTOLOGY,
    EntitySource,
    EntityType,
    GroupKind,
    MentionSource,
    RelationshipSource,
    RelationshipType,
    SelectorSubtype,
    SelectorType,
    validate_relationship,
)
from cipher.schemas.graph.organization import (
    MEMBERSHIP_RELATIONSHIPS,
    MovePeopleResult,
    MovePeopleSkipped,
    OrganizationAffiliation,
    OrganizationCreate,
    OrganizationMember,
    OrganizationPeopleParameters,
    OrganizationPeopleSortField,
    OrganizationPerson,
    OrganizationStructure,
    OrganizationSuggestion,
    OrganizationTree,
    OrganizationTreeNode,
    OrganizationUpdate,
    PaginatedOrganizationPeople,
)
from cipher.schemas.graph.resolution_feature import ResolutionFeature
from cipher.schemas.graph.selector import OwnedSelector, SelectorCreate, SelectorUpdate
from cipher.schemas.graph.vehicle import VehicleUpdate
from cipher.schemas.interaction.tag import TagSource, TagTargetType

_RETYPE_TARGETS = frozenset(
    {EntityType.PERSON, EntityType.ORGANIZATION, EntityType.PRODUCT, EntityType.GROUP, EntityType.LOCATION}
)

_DETAIL_TABLE = {
    EntityType.ORGANIZATION: OrganizationTable,
    EntityType.LOCATION: LocationTable,
    EntityType.SELECTOR: SelectorTable,
    EntityType.GROUP: GroupTable,
    EntityType.VEHICLE: VehicleTable,
}


# Column on each detail table that equals the entity node's id: location detail is bridged by shared id
# (`location.id == entity.id`); the others hang off an `entity_id` FK.
_DETAIL_KEY: dict[EntityType, QueryableAttribute[str]] = {
    EntityType.ORGANIZATION: OrganizationTable.entity_id,
    EntityType.LOCATION: LocationTable.id,
    EntityType.SELECTOR: SelectorTable.entity_id,
    EntityType.GROUP: GroupTable.entity_id,
    EntityType.VEHICLE: VehicleTable.entity_id,
}


def _detail_key(entity_type: EntityType) -> QueryableAttribute[str]:
    """Column on the detail table that equals the entity node's id."""
    return _DETAIL_KEY[entity_type]


NAME_TRGM_FLOOR = 0.3


def _trigram_name_match(normalized: "str | ColumnElement[str]"):  # noqa: ANN202
    """Display name at least `NAME_TRGM_FLOOR` trigram-similar to ``normalized``, through `ix_entity_name_trgm`.

    `%` is what the trigram index serves (`similarity() >= floor` alone recomputes it for every entity in
    scope: 60 ms vs 9 ms per name on rag); the explicit floor keeps the cut independent of
    `pg_trgm.similarity_threshold`.
    """
    return EntityTable.display_name_normalized.op("%")(normalized) & (
        func.similarity(EntityTable.display_name_normalized, normalized) >= NAME_TRGM_FLOOR
    )


def _name_search_terms(
    normalized: "str | ColumnElement[str]",
) -> tuple[ColumnElement[bool], ColumnElement[int], ColumnElement[float]]:
    """`search_by_name`'s match, rank (prefix 2, substring 1, fuzzy 0) and score, for a value or a column of values.

    Shared by the one-name search and the many-name `_trigram_matches`, so the two can't drift.
    """
    column = EntityTable.display_name_normalized
    trigram = _trigram_name_match(normalized)
    if isinstance(normalized, str):
        substring, prefix = column.ilike(f"%{normalized}%"), column.ilike(f"{normalized}%")
        name_match = or_(substring, trigram) if len(normalized) >= 2 else trigram
    else:
        substring = column.ilike(func.concat("%", normalized, "%"))
        prefix = column.ilike(func.concat(normalized, "%"))
        name_match = or_(and_(func.length(normalized) >= 2, substring), trigram)
    return name_match, case((prefix, 2), (substring, 1), else_=0), func.similarity(column, normalized)


class CandidateRequest(NamedTuple):
    """One name to find resolution candidates for (`get_resolution_candidates_many`)."""

    name: str
    normalized_value: str | None = None
    entity_type: EntityType | None = None
    selector_values: list[str] | None = None


_SUMMARY_COLUMNS = ("id", "entity_type", "display_name", "is_verified", "is_provisional")


def _summary(row, prefix: str) -> EntitySummary:
    """An `EntitySummary` from columns selected as `<prefix><column>` (two aliased entities in one row)."""
    return EntitySummary(**{c: row._mapping[f"{prefix}{c}"] for c in _SUMMARY_COLUMNS})


def _entity_with_selector(row) -> Entity:
    """Build an ``Entity`` from an ``(EntityTable, selector_type, selector_subtype, region_hint)`` result row."""
    entity = Entity.model_validate(row[0])
    if row[1] is not None:
        entity = entity.model_copy(update={"selector_type": row[1], "selector_subtype": row[2], "region_hint": row[3]})
    return entity


def _in_datasets(dataset_ids: list[str], column=EntityTable.dataset_ids):
    """A row belongs to any of these datasets or decks (`dataset_ids`, GIN-indexed)."""
    return column.overlap(cast(dataset_ids, ARRAY(Text)))


def _sub_org_links(dataset_ids: list[str] | None):
    """Confirmed `sub_org_of` edges `(child_id, parent_id)`, both units in `dataset_ids` when given."""
    rel = EntityRelationshipTable
    child, parent = EntityTable.__table__.alias("child_unit"), EntityTable.__table__.alias("parent_unit")
    stmt = select(rel.src_entity_id.label("child_id"), rel.dst_entity_id.label("parent_id")).where(
        rel.relationship_type == RelationshipType.SUB_ORG_OF
    )
    if dataset_ids:
        stmt = (
            stmt.join(child, child.c.id == rel.src_entity_id)
            .join(parent, parent.c.id == rel.dst_entity_id)
            .where(_in_datasets(dataset_ids, child.c.dataset_ids), _in_datasets(dataset_ids, parent.c.dataset_ids))
        )
    return stmt.subquery("sub_org_link")


def _edge_in_datasets(rel, person, dataset_ids: list[str]):
    """An edge found in these datasets, or an analyst-made one (no datasets) on a person who is in them."""
    return or_(
        _in_datasets(dataset_ids, rel.dataset_ids),
        and_(func.cardinality(rel.dataset_ids) == 0, _in_datasets(dataset_ids, person.dataset_ids)),
    )


def _counted_mentions(mention_where: list):  # noqa: ANN202
    """Each entity's correspondent flag, file and mention counts, totalled from its mentions (a subquery)."""
    return (
        select(
            MentionTable.entity_id,
            func.bool_or(MentionTable.field_path.like("header.%")).label("is_correspondent"),
            func.count(distinct(mention_source())).label("file_count"),
            func.count().label("mention_count"),
        )
        .where(*mention_where)
        .group_by(MentionTable.entity_id)
        .subquery()
    )


_ADD_ENTITY_DATASETS_SQL = """
UPDATE entity SET dataset_ids = ARRAY(SELECT DISTINCT unnest(dataset_ids || CAST(:datasets AS text[])))
WHERE id = ANY(:ids) AND NOT dataset_ids @> CAST(:datasets AS text[])
"""


_SELECTOR_LOOKUP_CHUNK = 5000
_MERGE_SELECTOR_ATTRIBUTES_SQL = """
UPDATE selector SET attributes = selector.attributes || v.attrs, date_updated = now()
FROM unnest(CAST(:ids AS text[]), CAST(CAST(:attrs AS text[]) AS jsonb[])) AS v(entity_id, attrs)
WHERE selector.entity_id = v.entity_id
"""


def _new_entity_row(entity: EntityCreate, *, has_detail: bool) -> EntityTable:
    """The `entity` row for a new entity (not yet added to a session)."""
    values = strip_null_bytes(entity.model_dump(by_alias=False, exclude={"tags"}))
    values["display_name_normalized"] = normalize_name(entity.display_name) if entity.display_name else ""
    # The resolver's names start provisional; an analyst's entity or a gazetteer place doesn't.
    values["is_provisional"] = (
        entity.entity_type in NAME_ENTITY_TYPES
        and entity.source != EntitySource.MANUAL
        and not (entity.entity_type == EntityType.LOCATION and has_detail)
    )
    return EntityTable(**values)


async def add_entity_datasets(session: AsyncSession, *, entity_ids: list[str], dataset_ids: list[str]) -> None:
    """Put entities in more datasets; their place, selector or group detail follows (`cipher_detail_dataset_ids`)."""
    if not entity_ids or not dataset_ids:
        return
    await session.execute(text(_ADD_ENTITY_DATASETS_SQL), {"ids": entity_ids, "datasets": dataset_ids})


class PostgresEntityRepository(EntityRepository):
    """Postgres datastore for entity nodes and their 1:1 detail rows."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def same_name_elsewhere(
        self, *, dataset_id: str, names: list[str], readable: list[str] | None, limit: int = 3
    ) -> dict[str, list[NameElsewhere]]:
        """Per full name, entities only in other datasets (`readable`; None: all) with that exact name, verified first.

        Name matching resolves within a dataset; these are suggestions across datasets, so only full names count
        (two or more tokens, none an initial) and only an exact transliterated or reordered match.
        """
        keys = {
            key: name
            for name in names
            if is_full_name(name)
            for key_type, key in blocking_keys(name).items()
            if key_type in ("translit", "sorted_tokens")
        }
        if not keys:
            return {}
        rows = await self.session.execute(
            text(
                """
                SELECT DISTINCT ON (k.key, e.id) k.key, e.id, e.display_name, e.entity_type, e.is_verified,
                       array(SELECT d.name FROM dataset d
                             WHERE d.id = ANY(e.dataset_ids)
                               AND (cast(:readable AS text[]) IS NULL OR d.id = ANY(cast(:readable AS text[])))
                             ORDER BY d.name) AS dataset_names
                FROM entity_name_key k JOIN entity e ON e.id = k.entity_id
                WHERE k.key_type IN ('translit', 'sorted_tokens') AND k.key = ANY(:keys)
                  AND NOT e.dataset_ids @> ARRAY[cast(:dataset_id AS text)]
                  AND (cast(:readable AS text[]) IS NULL OR e.dataset_ids && cast(:readable AS text[]))
                """
            ),
            {"keys": list(keys), "dataset_id": dataset_id, "readable": readable},
        )
        found: dict[str, dict[str, NameElsewhere]] = {}
        for row in rows.mappings():
            found.setdefault(keys[row["key"]], {})[row["id"]] = NameElsewhere(
                entity_id=row["id"],
                display_name=row["display_name"],
                entity_type=str(row["entity_type"]).lower(),
                is_verified=row["is_verified"],
                dataset_names=list(row["dataset_names"]),
            )
        return {
            name: sorted(entities.values(), key=lambda e: (not e.is_verified, e.display_name))[:limit]
            for name, entities in found.items()
        }

    async def restricted_evidence(self, entity_id: str, *, readable: list[str]) -> list[RestrictedEvidence]:
        """Evidence about the entity held only by datasets outside `readable`: counts and discoverable datasets only."""
        rows = await self.session.execute(
            text("SELECT * FROM cipher_restricted_evidence(:entity_id, cast(:readable AS text[])) ORDER BY kind"),
            {"entity_id": entity_id, "readable": readable},
        )
        return [
            RestrictedEvidence(
                kind=RestrictedEvidenceKind(row["kind"]),
                count=row["evidence_count"],
                datasets=[
                    GrantingDataset(id=dataset_id, name=name)
                    for dataset_id, name in zip(row["dataset_ids"], row["dataset_names"], strict=True)
                ],
                hidden_dataset_count=row["hidden_dataset_count"],
            )
            for row in rows.mappings()
        ]

    async def create_entity(
        self,
        entity: EntityCreate,
        detail: OrganizationCreate | LocationCreate | SelectorCreate | None = None,
        *,
        source: TagSource | None = None,
    ) -> Entity:
        """Create an entity node plus its type-specific detail row in one transaction.

        Its `tags` (and a location detail's) are recorded as `source`'s decision -- required when there are any.
        """
        tags = list(entity.tags or [])
        row = _new_entity_row(entity, has_detail=detail is not None)
        self.session.add(row)
        await self.session.flush()

        await refresh_entity_name_keys(
            self.session,
            entity_id=row.id,
            entity_type=entity.entity_type,
            display_name=entity.display_name,
            aliases=entity.aliases or [],
        )

        detail_table = _DETAIL_TABLE.get(entity.entity_type)
        if detail is not None and detail_table is not None:
            detail_values = strip_null_bytes(detail.model_dump(by_alias=False))
            tags += detail_values.pop("tags", None) or []
            if entity.entity_type == EntityType.LOCATION:
                # Location detail is bridged by shared id (like person), not an
                # entity_id FK: the detail row *is* the entity node's geo half.
                detail_values.pop("entity_id", None)
                detail_values.pop("children", None)
                detail_values = with_shape(detail_values)
                detail_values["id"] = row.id
            else:
                detail_values["entity_id"] = row.id
            self.session.add(detail_table(**detail_values))
            if entity.entity_type == EntityType.LOCATION:
                await self.session.flush()  # the location row must exist before the FK points at it
                row.location_id = row.id
        elif entity.entity_type == EntityType.ORGANIZATION:
            self.session.add(OrganizationTable(entity_id=row.id))
        elif entity.entity_type == EntityType.VEHICLE:
            self.session.add(VehicleTable(entity_id=row.id))
        elif entity.entity_type == EntityType.GROUP:
            # a group named in text (a team, club or committee): a club until an analyst says otherwise
            self.session.add(
                GroupTable(entity_id=row.id, dataset_ids=list(entity.dataset_ids), kind=GroupKind.CLUB, key=row.id)
            )
        if entity.entity_type == EntityType.PERSON:
            self.session.add(PersonTable(id=row.id))
            await self.session.flush()
            row.person_id = row.id

        result = Entity.model_validate(row)
        await self.session.flush()
        if tags:
            if source is None:
                raise ValueError("Entity tags need a source (who or what tagged them)")
            await PostgresTagRepository(self.session).set_tags(
                target_type=TagTargetType.ENTITY, target_id=result.id, tags=tags, source=source
            )
            return required(await self.get_entity(result.id), entity_name="Entity", identifier=result.id)
        return result

    async def get_entity(self, entity_id: str) -> Entity | None:
        """Retrieve an entity node by ID (with its selector type/subtype, when it is a selector)."""
        result = await self.session.execute(
            select(EntityTable, SelectorTable.selector_type, SelectorTable.selector_subtype, SelectorTable.region_hint)
            .outerjoin(SelectorTable, SelectorTable.entity_id == EntityTable.id)
            .where(EntityTable.id == entity_id)
        )
        row = result.first()
        return _entity_with_selector(row) if row else None

    async def update_entity(self, entity_id: str, data: EntityUpdate, *, user_id: str) -> Entity | None:
        """Patch an entity node; a `tags` list is recorded as `user_id`'s edit."""
        if data.tags is not None and await self.get_entity(entity_id) is not None:
            await PostgresTagRepository(self.session).set_tags(
                target_type=TagTargetType.ENTITY, target_id=entity_id, tags=data.tags, source=TagSource.user(user_id)
            )
        patch = data.model_dump(exclude_unset=True, exclude={"tags"}, by_alias=False)
        if "display_name" in patch and patch["display_name"] is not None:
            patch["display_name_normalized"] = normalize_name(patch["display_name"])
            patch["is_display_name_set"] = True
        if not patch:
            return await self.get_entity(entity_id)
        stmt = update(EntityTable).where(EntityTable.id == entity_id).values(**patch).returning(EntityTable)
        result = await self.session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is not None and {"display_name", "aliases"} & patch.keys():
            await refresh_entity_name_keys(
                self.session,
                entity_id=row.id,
                entity_type=row.entity_type,
                display_name=row.display_name,
                aliases=row.aliases or [],
            )
        entity = Entity.model_validate(row) if row else None
        return entity

    async def add_event(self, event_id: str) -> Entity:
        """Add an event to the graph: an `event` entity sharing the event's id. Adding it twice is a no-op.

        Raises:
            EntityNotFoundError: if there is no such event.
        """
        if (existing := await self.get_entity(event_id)) is not None:
            return existing
        event = await self.session.get(EventTable, event_id)
        if event is None:
            raise EntityNotFoundError("Event", event_id)
        title = event.title[:512]
        row = EntityTable(
            id=event.id,
            event_id=event.id,
            entity_type=EntityType.EVENT,
            display_name=title,
            display_name_normalized=normalize_name(title),
            dataset_ids=list(event.dataset_ids),
            source=EntitySource.MANUAL,
            is_verified=True,
        )
        self.session.add(row)
        await self.session.flush()
        result = Entity.model_validate(row)
        await self.session.flush()
        return result

    async def remove_event(self, event_id: str) -> Removed:
        """Take an event out of the graph (its entity node); the event itself is kept."""
        return await self.delete_entity(event_id) if await self.session.get(EntityTable, event_id) else Removed()

    async def delete_entity(self, entity_id: str) -> Removed:
        """Delete an entity node (detail rows, mentions, and edges cascade or null out) and its tags.

        One another dataset also holds only leaves the caller's datasets (`delete_or_detach`).
        """
        removed = await delete_or_detach(self.session, EntityTable, EntityTable.id == entity_id)
        await PostgresTagRepository(self.session).delete_for_targets(
            target_type=TagTargetType.ENTITY, target_ids=removed.deleted
        )
        return removed

    async def attach_to_dataset(self, *, entity_ids: list[str], dataset_id: str) -> int:
        """Add a dataset or deck to these entities (the ones the caller can see). Returns how many were added."""
        result = await self.session.execute(
            update(EntityTable)
            .where(EntityTable.id.in_(entity_ids), ~EntityTable.dataset_ids.contains([dataset_id]))
            .values(dataset_ids=EntityTable.dataset_ids + [dataset_id])
        )
        return affected_rows(result)

    async def detach_from_dataset(self, entity_id: str, *, dataset_id: str) -> bool:
        """Take a dataset or deck off an entity; False when it has mentions there (unresolve those first).

        Raises:
            EntityNotFoundError: if the entity doesn't exist or the caller can't see it.
        """
        entity = await self.session.get(EntityTable, entity_id)
        if entity is None:
            raise EntityNotFoundError("Entity", entity_id)
        mentioned = select(MentionTable.id).where(
            MentionTable.entity_id == entity_id, MentionTable.dataset_ids.contains([dataset_id])
        )
        if await self.session.scalar(mentioned.exists().select()):
            return False
        await self.session.execute(
            update(EntityTable)
            .where(EntityTable.id == entity_id)
            .values(dataset_ids=func.array_remove(EntityTable.dataset_ids, dataset_id))
        )
        return True

    async def delete_empty_provisional(self, dataset_id: str) -> int:
        """Drop a dataset's auto-created entities left with no mentions and no edges (e.g. after a re-extraction).

        Verified, canonical (person / place bridged, analyst-made) and selector entities are never touched.
        """
        result = await self.session.execute(
            delete(EntityTable).where(
                EntityTable.dataset_ids == [dataset_id],
                ~is_canonical_entity(),
                ~EntityTable.is_verified,
                EntityTable.entity_type != EntityType.SELECTOR,
                ~select(MentionTable.id).where(MentionTable.entity_id == EntityTable.id).exists(),
                ~select(EntityRelationshipTable.id)
                .where(
                    or_(
                        EntityRelationshipTable.src_entity_id == EntityTable.id,
                        EntityRelationshipTable.dst_entity_id == EntityTable.id,
                    )
                )
                .exists(),
            )
        )
        return affected_rows(result)

    async def delete_nonmanual_by_dataset_id(self, dataset_id: str) -> dict[str, int]:
        """Drop a dataset's extraction-built entities (+ their detail) for reset-entities.

        Keeps anything an analyst authored (`source = manual`). `organization` /
        `selector` detail cascade on the `entity` delete; `location` detail is a
        shared-id bridge (`entity.location_id -> location.id`, SET NULL) so its
        rows are removed explicitly first -- but only the bridged ones, leaving
        standalone `location` rows (e.g. a photo's EXIF point with no entity)
        untouched. One another dataset also holds just leaves this dataset, unless a
        mention here still names it (a text both datasets hold keeps its mentions).
        Returns `{"entities": n, "locations": m, "entities_detached": k}`.
        """
        doomed = select(EntityTable.id).where(
            EntityTable.dataset_ids == [dataset_id],
            EntityTable.source != EntitySource.MANUAL,
        )
        detached = await self.session.execute(
            update(EntityTable)
            .where(
                EntityTable.dataset_ids.contains([dataset_id]),
                EntityTable.dataset_ids != [dataset_id],
                EntityTable.source != EntitySource.MANUAL,
                ~select(MentionTable.id)
                .where(MentionTable.entity_id == EntityTable.id, MentionTable.dataset_ids.contains([dataset_id]))
                .exists(),
            )
            .values(dataset_ids=func.array_remove(EntityTable.dataset_ids, dataset_id))
            .execution_options(synchronize_session=False)
        )
        loc_result = await self.session.execute(
            delete(LocationTable).where(
                LocationTable.id.in_(
                    select(EntityTable.location_id).where(
                        EntityTable.id.in_(doomed), EntityTable.location_id.is_not(None)
                    )
                )
            )
        )
        ent_result = await self.session.execute(delete(EntityTable).where(EntityTable.id.in_(doomed)))
        return {
            "entities": affected_rows(ent_result),
            "locations": affected_rows(loc_result),
            "entities_detached": affected_rows(detached),
        }

    async def _list_stats(
        self,
        entity_ids: list[str],
        *,
        mention_where: list,
        evidence=None,  # noqa: ANN001
    ) -> dict[str, dict[str, int]]:
        """Mention / file / edge / pending-match counts for one page of entity rows (from `evidence` when given)."""
        if not entity_ids:
            return {}
        stats: dict[str, dict[str, int]] = {entity_id: {} for entity_id in entity_ids}
        mention_rows = await self.session.execute(
            select(
                evidence.c.entity_id, evidence.c.mention_count, evidence.c.file_count, evidence.c.is_correspondent
            ).where(evidence.c.entity_id.in_(entity_ids))
            if evidence is not None
            else select(
                MentionTable.entity_id,
                func.count(MentionTable.id),
                func.count(distinct(mention_source())),
                func.bool_or(MentionTable.field_path.like("header.%")),
            )
            .where(*mention_where, MentionTable.entity_id.in_(entity_ids))
            .group_by(MentionTable.entity_id)
        )
        for entity_id, mention_count, file_count, is_correspondent in mention_rows.all():
            stats[entity_id].update(
                mention_count=mention_count, file_count=file_count, is_correspondent=bool(is_correspondent)
            )

        endpoints = union_all(
            select(EntityRelationshipTable.src_entity_id.label("entity_id")).where(
                EntityRelationshipTable.src_entity_id.in_(entity_ids)
            ),
            select(EntityRelationshipTable.dst_entity_id.label("entity_id")).where(
                EntityRelationshipTable.dst_entity_id.in_(entity_ids)
            ),
        ).subquery()
        edge_rows = await self.session.execute(
            select(endpoints.c.entity_id, func.count()).group_by(endpoints.c.entity_id)
        )
        for entity_id, relationship_count in edge_rows.all():
            stats[entity_id]["relationship_count"] = relationship_count

        match_entity = func.coalesce(EntityMatchTable.provisional_entity_id, EntityMatchTable.entity_id)
        match_rows = await self.session.execute(
            select(match_entity, func.count(EntityMatchTable.id))
            .where(
                EntityMatchTable.status == EntityMatchStatus.PENDING,
                or_(
                    EntityMatchTable.entity_id.in_(entity_ids),
                    EntityMatchTable.provisional_entity_id.in_(entity_ids),
                ),
            )
            .group_by(match_entity)
        )
        for entity_id, pending_match_count in match_rows.all():
            if entity_id in stats:
                stats[entity_id]["pending_match_count"] = pending_match_count
        return stats

    async def list_entities(self, request: EntitySearchParameters) -> PaginatedEntitiesResponse:
        """List/filter entity nodes with pagination and sorting."""
        # A plan cached from earlier searches ignores the words: 9 s instead of 56 ms for a common one on rag.
        await self.session.execute(text("SET LOCAL plan_cache_mode = force_custom_plan"))
        where = []
        if request.dataset_ids:
            where.append(_in_datasets(request.dataset_ids))
        if request.entity_type:
            where.append(EntityTable.entity_type == request.entity_type)
        if request.is_verified is not None:
            where.append(EntityTable.is_verified == request.is_verified)
        if request.provisional is not None:
            # provisional = auto-created by the resolver, awaiting verification or a merge
            where.append(~is_canonical_entity() if request.provisional else is_canonical_entity())
            if request.provisional:
                where.append(EntityTable.entity_type != EntityType.SELECTOR)
        # mention counts come from `entity_evidence` (counted ahead of time) unless an unusual tag set is left out
        precounted = not request.exclude_source_tags or set(request.exclude_source_tags) == set(HIDEABLE_SOURCE_TAGS)
        if request.exclude_source_tags and not precounted:
            where.append(
                select(MentionTable.id)
                .where(
                    MentionTable.entity_id == EntityTable.id,
                    outside_source_tags_any(request.exclude_source_tags),
                )
                .exists()
            )
        if request.tags:
            where.append(EntityTable.tags.has_any(array(request.tags)))
        if request.negative_tags:
            where.append(~EntityTable.tags.has_any(array(request.negative_tags)))
        if request.query:
            floor = normalize_name(request.query)
            where.append(
                entities_where(
                    or_(
                        EntityTable.display_name_normalized.ilike(f"%{floor}%"),
                        _trigram_name_match(floor),
                    ),
                    name=floor,
                    name_like=f"%{floor}%",
                    min_similarity=NAME_TRGM_FLOOR,
                )
            )
        if request.selector_type:
            where.append(
                EntityTable.id.in_(
                    select(SelectorTable.entity_id).where(SelectorTable.selector_type == request.selector_type)
                )
            )
        if request.selector_subtype:
            where.append(
                EntityTable.id.in_(
                    select(SelectorTable.entity_id).where(SelectorTable.selector_subtype == request.selector_subtype)
                )
            )
        if request.country:
            country = request.country.lower()
            located = aliased(EntityTable)
            # a union, not an OR of three lists: the OR checks every entity in scope against each
            where.append(
                EntityTable.id.in_(
                    union_all(
                        select(OrganizationTable.entity_id).where(func.lower(OrganizationTable.country) == country),
                        select(located.id)
                        .join(LocationTable, LocationTable.id == located.location_id)
                        .where(func.lower(LocationTable.country) == country),
                        select(SelectorTable.entity_id).where(func.lower(SelectorTable.region_hint) == country),
                    )
                )
            )
        if request.has_country is not None:
            # EXISTS, not IN: NOT IN on a NULL location_id is NULL, which would drop every entity
            has_country = or_(
                select(OrganizationTable.entity_id)
                .where(OrganizationTable.entity_id == EntityTable.id, OrganizationTable.country.is_not(None))
                .correlate(EntityTable)
                .exists(),
                select(LocationTable.id)
                .where(LocationTable.id == EntityTable.location_id, LocationTable.country.is_not(None))
                .correlate(EntityTable)
                .exists(),
                select(SelectorTable.id)
                .where(SelectorTable.entity_id == EntityTable.id, SelectorTable.region_hint.is_not(None))
                .correlate(EntityTable)
                .exists(),
            )
            where.append(has_country if request.has_country else not_(has_country))
        if request.is_top_level is not None:
            units = select(_sub_org_links(request.dataset_ids).c.child_id)
            where.append(EntityTable.id.not_in(units) if request.is_top_level else EntityTable.id.in_(units))
        if request.date_of_birth_from or request.date_of_birth_to:
            dob_where = []
            if request.date_of_birth_from:
                dob_where.append(PersonTable.date_of_birth >= request.date_of_birth_from)
            if request.date_of_birth_to:
                dob_where.append(PersonTable.date_of_birth <= request.date_of_birth_to)
            where.append(EntityTable.person_id.in_(select(PersonTable.id).where(*dob_where)))

        mention_where = [MentionTable.entity_id.is_not(None)]
        if request.dataset_ids:
            mention_where.append(MentionTable.dataset_ids.overlap(request.dataset_ids))
        if request.exclude_source_tags:
            # counts (and the evidence order) cover only the evidence left after the exclusion
            mention_where.append(outside_source_tags_any(request.exclude_source_tags))
        evidence = None
        if precounted and (
            request.exclude_source_tags
            or request.sources
            or (request.min_mentions or 0) > 1
            or request.sort_by in (EntitySortField.FILE_COUNT, EntitySortField.EVIDENCE)
            or (request.sort_by == EntitySortField.MENTION_COUNT and not request.query)
        ):
            evidence = await self._evidence_totals(
                dataset_ids=request.dataset_ids,
                visible=bool(request.exclude_source_tags),
                sources=request.sources,
            )
            # one lookup for every count condition (several IN lists over the same totals plan badly)
            kept = [evidence.c.mention_count >= max(request.min_mentions or 1, 1)]
            if request.sources:
                kept.append(evidence.c.is_found)
            if request.exclude_source_tags or request.sources or (request.min_mentions or 0) > 1:
                where.append(EntityTable.id.in_(select(evidence.c.entity_id).where(*kept)))
        elif request.min_mentions and request.min_mentions > 1:
            where.append(
                EntityTable.id.in_(
                    select(MentionTable.entity_id)
                    .where(*mention_where)
                    .group_by(MentionTable.entity_id)
                    .having(func.count() >= request.min_mentions)
                )
            )

        count_result = await self.session.execute(select(func.count(EntityTable.id)).where(*where))
        total = count_result.scalar_one()

        descending = request.sort_order == SortOrder.DESC
        name_key = (EntityTable.display_name_normalized.collate("C"), False)
        joins: list[tuple[Any, Any]] = []
        order: list[tuple[Any, bool]]
        if request.sort_by == EntitySortField.MENTION_COUNT and request.query:
            # typeahead: a name query leaves few rows, so count per match instead of totalling the dataset
            mentions = select(func.count()).where(MentionTable.entity_id == EntityTable.id, *mention_where)
            order = [(mentions.scalar_subquery(), descending), name_key, (EntityTable.id, False)]
        elif request.sort_by == EntitySortField.FILE_COUNT:
            # most files, then most mentions
            evidence = evidence if evidence is not None else _counted_mentions(mention_where)
            joins.append((evidence, evidence.c.entity_id == EntityTable.id))
            order = [
                (func.coalesce(evidence.c.file_count, 0), descending),
                (func.coalesce(evidence.c.mention_count, 0), descending),
                name_key,
            ]
        elif request.sort_by == EntitySortField.MENTION_COUNT and evidence is not None:
            joins.append((evidence, evidence.c.entity_id == EntityTable.id))
            order = [(func.coalesce(evidence.c.mention_count, 0), descending), name_key, (EntityTable.id, False)]
        elif request.sort_by == EntitySortField.MENTION_COUNT:
            mention_totals = (
                # count(*) not count(id): answerable from ix_mention_dataset_entity alone (index-only scan)
                select(MentionTable.entity_id, func.count().label("mention_count"))
                .where(*mention_where)
                .group_by(MentionTable.entity_id)
                .subquery()
            )
            joins.append((mention_totals, mention_totals.c.entity_id == EntityTable.id))
            order = [(func.coalesce(mention_totals.c.mention_count, 0), descending), name_key, (EntityTable.id, False)]
        elif request.sort_by == EntitySortField.EVIDENCE:
            # correspondents (named in an email header) first, then most files, then most mentions
            evidence = evidence if evidence is not None else _counted_mentions(mention_where)
            joins.append((evidence, evidence.c.entity_id == EntityTable.id))
            order = [
                (func.coalesce(evidence.c.is_correspondent, False), descending),
                (func.coalesce(evidence.c.file_count, 0), descending),
                (func.coalesce(evidence.c.mention_count, 0), descending),
                name_key,
            ]
        elif request.sort_by == EntitySortField.RELEVANCE and request.query:
            # typeahead: exact name, then prefix, then substring, then closest trigram (typo) match
            floor = normalize_name(request.query)
            name = EntityTable.display_name_normalized
            order = [
                (name == floor, True),
                (name.startswith(floor, autoescape=True), True),
                (name.contains(floor, autoescape=True), True),
                (func.similarity(name, floor), True),
                (func.length(name), False),
            ]
        else:
            sort_column = {
                EntitySortField.DISPLAY_NAME: EntityTable.display_name_normalized.collate("C"),
                EntitySortField.DATE_CREATED: EntityTable.date_created,
                EntitySortField.DATE_UPDATED: EntityTable.date_updated,
            }[request.sort_by]
            order = [(sort_column, descending), name_key, (EntityTable.id, False)]

        rows = await self._ranked_page(request=request, where=where, order=order, joins=joins)
        return await self._list_page(
            request=request, total=total, rows=rows, mention_where=mention_where, evidence=evidence
        )

    async def _ranked_page(
        self,
        *,
        request: EntitySearchParameters,
        where: list,
        order: list[tuple[Any, bool]],
        joins: list[tuple[Any, Any]],
    ) -> Sequence[Any]:
        """One page of entities with their selector columns, in `order` (`(key, descending)` pairs).

        The page is ranked on entity ids and sort keys alone, and only its rows are joined to the full entity and
        selector rows: sorting every full row of a large dataset took most of a second.
        """
        keys = [key.label(f"sort_{i}") for i, (key, _) in enumerate(order)]
        ranked = select(EntityTable.id.label("entity_id"), *keys).select_from(EntityTable)
        for joined, onclause in joins:
            ranked = ranked.outerjoin(joined, onclause)
        ranked = (
            ranked.where(*where)
            .order_by(*(desc(key) if descending else asc(key) for key, descending in order))
            .offset((request.page - 1) * request.limit)
            .limit(request.limit)
            .subquery()
        )
        result = await self.session.execute(
            select(EntityTable, SelectorTable.selector_type, SelectorTable.selector_subtype, SelectorTable.region_hint)
            .join(ranked, ranked.c.entity_id == EntityTable.id)
            .outerjoin(SelectorTable, SelectorTable.entity_id == EntityTable.id)
            .order_by(
                *(
                    desc(ranked.c[f"sort_{i}"]) if descending else asc(ranked.c[f"sort_{i}"])
                    for i, (_, descending) in enumerate(order)
                )
            )
        )
        return result.all()

    async def _evidence_totals(  # noqa: ANN202
        self, *, dataset_ids: list[str] | None, visible: bool, sources: list[MentionSource] | None = None
    ):
        """Each entity's precounted mentions, files and correspondent flag over these datasets, as a subquery.

        Recounts first when only a few rows are stale (an analyst's edits).
        """
        if 0 < await stale_evidence_count(self.session, dataset_ids=dataset_ids) <= INLINE_RECOUNT_LIMIT:
            await refresh_entity_evidence(self.session, dataset_ids=dataset_ids)
        ev = EntityEvidenceTable
        prefix = "visible_" if visible else ""
        if dataset_ids and len(dataset_ids) == 1:  # one row per entity already: no grouping to do
            return (
                select(
                    ev.entity_id,
                    getattr(ev, f"{prefix}mention_count").label("mention_count"),
                    getattr(ev, f"{prefix}file_count").label("file_count"),
                    getattr(ev, f"{prefix}is_correspondent").label("is_correspondent"),
                    (ev.extractors.overlap([str(source) for source in sources]) if sources else literal(True)).label(
                        "is_found"
                    ),
                )
                .where(ev.dataset_id == dataset_ids[0])
                .subquery()
            )
        return (
            select(
                ev.entity_id,
                func.sum(getattr(ev, f"{prefix}mention_count")).label("mention_count"),
                func.sum(getattr(ev, f"{prefix}file_count")).label("file_count"),
                func.bool_or(getattr(ev, f"{prefix}is_correspondent")).label("is_correspondent"),
                (
                    func.bool_or(ev.extractors.overlap([str(source) for source in sources]))
                    if sources
                    else literal(True)
                ).label("is_found"),
            )
            .where(*([ev.dataset_id.in_(dataset_ids)] if dataset_ids else []))
            .group_by(ev.entity_id)
            .subquery()
        )

    async def _list_page(
        self,
        *,
        request: EntitySearchParameters,
        total: int,
        rows: Sequence[Any],
        mention_where: list,
        evidence=None,  # noqa: ANN001
    ) -> PaginatedEntitiesResponse:
        entities = [_entity_with_selector(row) for row in rows]
        stats = await self._list_stats([e.id for e in entities], mention_where=mention_where, evidence=evidence)
        if request.entity_type == EntityType.ORGANIZATION and entities:
            links = _sub_org_links(request.dataset_ids)
            for parent_id, count in await self.session.execute(
                select(links.c.parent_id, func.count(distinct(links.c.child_id)))
                .where(links.c.parent_id.in_([e.id for e in entities]))
                .group_by(links.c.parent_id)
            ):
                stats.setdefault(parent_id, {})["sub_unit_count"] = count
        suggestions = await self._merge_suggestions([e.id for e in entities]) if request.provisional else {}
        data = [
            EntityListItem(**e.model_dump(), **stats.get(e.id, {}), merge_suggestions=suggestions.get(e.id, []))
            for e in entities
        ]
        return PaginatedEntitiesResponse(total=total, page=request.page, limit=request.limit, data=data)

    async def attribute_values(self, entity_id: str) -> list[EntityAttributeValues]:
        """Each attribute the data gives the entity (not its name), its values by evidence, and any conflict."""
        entity = await self.session.get(EntityTable, entity_id)
        if entity is None:
            raise EntityNotFoundError("Entity", entity_id)
        spec = ONTOLOGY.get(entity.entity_type)
        attributes = sorted((spec.mention_attributes if spec else frozenset()) - {"name"})
        if spec is None or not attributes:
            return []
        rows = await self.session.execute(
            text(
                f"""SELECT v.entity_attribute, v.normalized_value, v.mentions, v.files,
                          ARRAY(SELECT DISTINCT {first_copy_sql("s.source")} FROM unnest(v.sources[1:5]) s(source)),
                          v.extractors
                   FROM (SELECT m.entity_attribute, m.normalized_value, count(*) AS mentions,
                                count(DISTINCT {source_sql()}) AS files,
                                array_agg(DISTINCT {source_sql()}) AS sources,
                                array_agg(DISTINCT m.extractor) FILTER (WHERE m.extractor IS NOT NULL) AS extractors
                         FROM mention m
                         WHERE m.entity_id = :entity_id AND m.entity_attribute = ANY(:attributes)
                           AND m.normalized_value IS NOT NULL
                         GROUP BY 1, 2) v
                   ORDER BY v.entity_attribute, v.files DESC, v.mentions DESC, v.normalized_value"""
            ),
            {"entity_id": entity_id, "attributes": attributes},
        )
        found_rows = rows.tuples().all()
        paths = dict(
            (
                await self.session.execute(
                    select(FileTable.id, FileTable.path).where(
                        FileTable.id.in_({file_id for row in found_rows for file_id in row[4] or []})
                    )
                )
            )
            .tuples()
            .all()
        )
        values: dict[str, list[AttributeValue]] = {}
        for attribute, value, mentions, files, file_ids, extractors in found_rows:
            values.setdefault(attribute, []).append(
                AttributeValue(
                    value=value,
                    mention_count=mentions,
                    file_count=files,
                    files=[AttributeFile(id=f, path=paths[f]) for f in file_ids or [] if f in paths],
                    sources=extractors or [],
                )
            )
        person = await self.session.get(PersonTable, entity.person_id) if entity.person_id else None
        chosen: dict[str, list[str]] = (
            {
                "date_of_birth": [person.date_of_birth.isoformat()] if person.date_of_birth else [],
                "sex": [str(person.sex.value)] if person.sex else [],
                "place_of_birth": [person.place_of_birth] if person.place_of_birth else [],
                "nationality": list(person.nationalities or []),
            }
            if person
            else {}
        )
        one_value = spec.one_value_attributes
        return [
            EntityAttributeValues(
                attribute=attribute,
                values=found,
                chosen=chosen.get(attribute, []),
                is_one_value=attribute in one_value,
                is_conflicting=attribute in one_value and len(found) > 1 and not chosen.get(attribute),
            )
            for attribute, found in values.items()
        ]

    async def _merge_suggestions(self, entity_ids: list[str]) -> dict[str, list[MergeSuggestion]]:
        """Pending merge rows for these auto-created entities, best first, with the target's name."""
        if not entity_ids:
            return {}
        target = EntityTable.__table__.alias("target")
        canonical = is_canonical_entity(target.c)
        rows = await self.session.execute(
            select(EntityMatchTable, target.c.display_name, target.c.entity_type, canonical.label("canonical"))
            .join(target, target.c.id == EntityMatchTable.entity_id)
            .where(
                EntityMatchTable.provisional_entity_id.in_(entity_ids),
                EntityMatchTable.status == EntityMatchStatus.PENDING,
            )
            .order_by(desc(EntityMatchTable.similarity_score))
        )
        out: dict[str, list[MergeSuggestion]] = {}
        for match, name, entity_type, is_canonical in rows.all():
            features = sorted(
                (
                    ResolutionFeature.model_validate(f)
                    for f in (match.explanation or {}).get("features", [])
                    if f.get("level") not in ("none", "conflict")
                    and ((f.get("contribution") or 0) > 0 or f.get("detail"))
                ),
                key=lambda f: -f.contribution,
            )
            out.setdefault(match.provisional_entity_id, []).append(
                MergeSuggestion(
                    match_id=match.id,
                    entity_id=match.entity_id,
                    entity_name=name,
                    entity_type=entity_type,
                    entity_is_provisional=not is_canonical,
                    similarity_score=match.similarity_score,
                    features=features[:3],
                )
            )
        return out

    async def entity_breakdown(self, *, dataset_ids: list[str] | None = None) -> EntityBreakdown:
        """Counts of these datasets' entities (all, if none) by type / selector type / selector subtype."""
        ent_where = [_in_datasets(dataset_ids)] if dataset_ids else []

        by_type = (
            await self.session.execute(
                select(EntityTable.entity_type, func.count(EntityTable.id))
                .where(*ent_where)
                .group_by(EntityTable.entity_type)
                .order_by(func.count(EntityTable.id).desc(), EntityTable.entity_type)
            )
        ).all()
        selector_counts = (await self.session.execute(selector_counts_query(dataset_ids))).all()
        by_sel_type: Counter[str] = Counter()
        by_sel_subtype: Counter[str] = Counter()
        for selector_type, selector_subtype, count in selector_counts:
            by_sel_type[selector_type] += count
            if selector_subtype is not None:
                by_sel_subtype[selector_subtype] += count

        def most_first(counts: Counter[str]) -> list[BreakdownItem]:
            return [BreakdownItem(key=str(k), count=n) for k, n in sorted(counts.items(), key=lambda i: (-i[1], i[0]))]

        return EntityBreakdown(
            total=sum(n for _, n in by_type),
            by_entity_type=[BreakdownItem(key=str(k), count=n) for k, n in by_type],
            by_selector_type=most_first(by_sel_type),
            by_selector_subtype=most_first(by_sel_subtype),
        )

    async def find_by_normalized_name(
        self, *, dataset_id: str, entity_type: EntityType, normalized_value: str
    ) -> Entity | None:
        """Exact match on `display_name_normalized` -- the resolution blocking key for names.

        Matches entities in the dataset or an open deck (`resolvable_in`). Person lookups prefer
        canonical bridge nodes (face clusters, analyst-made and promoted people) over auto-created ones.
        """
        scope = resolvable_in(dataset_id)
        prefer_global = EntityTable.id  # stable fallback ordering
        if entity_type == EntityType.PERSON:
            prefer_global = EntityTable.is_provisional
        stmt = (
            select(EntityTable)
            .where(
                EntityTable.entity_type == entity_type,
                EntityTable.display_name_normalized == normalized_value,
                scope,
            )
            .order_by(prefer_global)
            .limit(1)
        )
        row = (await self.session.execute(stmt)).scalar_one_or_none()
        return Entity.model_validate(row) if row else None

    async def search_by_name(
        self,
        *,
        dataset_id: str | None,
        query: str,
        limit: int = 10,
        entity_type: EntityType | None = None,
        exclude_selectors: bool = False,
    ) -> list[EntitySearchResult]:
        """Substring + trigram fuzzy search on the normalized display name.

        A plain ``ilike`` substring branch (for queries of 2+ chars) keeps short
        prefixes matching long values like email selectors, where trigram
        similarity stays under the floor until most of the string is typed.
        """
        name = normalize_name(query)
        name_match, rank, score = _name_search_terms(name)
        where = [
            entities_where(
                name_match,
                name=name,
                name_like=f"%{name}%" if len(name) >= 2 else None,
                min_similarity=NAME_TRGM_FLOOR,
            )
        ]
        if dataset_id is not None:
            where.append(resolvable_in(dataset_id))
        if entity_type:
            where.append(EntityTable.entity_type == entity_type)
        if exclude_selectors:
            where.append(EntityTable.entity_type != EntityType.SELECTOR)

        # Canonical entities ahead of auto-created ones (a name's many provisional
        # spellings would otherwise fill the page), then prefix hits, other
        # substring hits, pure fuzzy -- each tier by descending trigram score.
        stmt = (
            select(EntityTable, score.label("score"))
            .where(*where)
            .order_by(desc(is_canonical_entity()), desc(rank), desc("score"), EntityTable.id)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return [
            EntitySearchResult(
                **EntitySummary.model_validate(row).model_dump(),
                match_reason="name trigram",
                score=max(0.0, min(1.0, float(value))),
            )
            for row, value in result.all()
        ]

    async def get_resolution_candidates(
        self,
        *,
        name: str,
        dataset_id: str | None,
        entity_type: EntityType | None = None,
        normalized_value: str | None = None,
        selector_values: list[str] | None = None,
        cross_dataset: bool = False,
        limit: int = 50,
    ) -> list[ResolutionCandidate]:
        """Blocking-only candidate generation for entity resolution (R1).

        Unions four strategies, best-first: the person/org that already
        `has_selector` a value the mention sits next to (`selector_values`) ->
        exact folded name -> `entity_name_key` blocking (transliterated /
        phonetic / surname / ...) -> name trigram. Returns deduped
        `ResolutionCandidate`s with `blocked_by` set; scoring is R2.
        """
        request = CandidateRequest(
            name=name, normalized_value=normalized_value, entity_type=entity_type, selector_values=selector_values
        )
        found = await self.get_resolution_candidates_many(
            {"": request}, dataset_id=dataset_id, cross_dataset=cross_dataset, limit=limit
        )
        return found.get("", [])

    async def get_resolution_candidates_many(
        self,
        requests: dict[str, CandidateRequest],
        *,
        dataset_id: str | None,
        cross_dataset: bool = False,
        limit: int = 50,
    ) -> dict[str, list[ResolutionCandidate]]:
        """`get_resolution_candidates` for many names at once: one query per strategy, not per name."""
        if dataset_id is None and not cross_dataset:
            raise ValueError("Resolution candidates need a dataset_id unless cross_dataset")
        scope = None if cross_dataset else dataset_id
        normalized = {key: r.normalized_value or normalize_name(r.name) for key, r in requests.items()}
        acc: dict[str, dict[str, dict]] = {key: {} for key in requests}  # request -> entity -> blocked_by/trigram

        def _mark(key: str, entity_id: str, tag: str, trigram: float | None = None) -> None:
            slot = acc[key].setdefault(entity_id, {"blocked_by": set(), "trigram": None})
            slot["blocked_by"].add(tag)
            if trigram is not None and (slot["trigram"] is None or trigram > slot["trigram"]):
                slot["trigram"] = trigram

        if values := sorted({v for r in requests.values() for v in r.selector_values or ()}):
            actor_q = (
                select(SelectorTable.normalized_value, EntityRelationshipTable.src_entity_id)
                .join(SelectorTable, SelectorTable.entity_id == EntityRelationshipTable.dst_entity_id)
                .where(
                    SelectorTable.normalized_value.in_(values),
                    EntityRelationshipTable.relationship_type == RelationshipType.HAS_SELECTOR,
                )
                .distinct()
            )
            if scope is not None:
                actor_q = actor_q.join(EntityTable, EntityTable.id == EntityRelationshipTable.src_entity_id).where(
                    resolvable_in(scope)
                )
            actors: dict[str, set[str]] = {}
            for value, eid in (await self.session.execute(actor_q)).all():
                actors.setdefault(value, set()).add(eid)
            for key, r in requests.items():
                for eid in {eid for v in r.selector_values or () for eid in actors.get(v, ())}:
                    _mark(key, eid, "selector")

        # Selectors resolve by value, never by name -- keep them out of the
        # name/trigram branches (they otherwise trigram-match their own
        # address string and get vetoed downstream).
        if names := sorted({n for n in normalized.values() if n}):
            exact_q = select(EntityTable.display_name_normalized, EntityTable.entity_type, EntityTable.id).where(
                EntityTable.display_name_normalized.in_(names), EntityTable.entity_type != EntityType.SELECTOR
            )
            if scope is not None:
                exact_q = exact_q.where(resolvable_in(scope))
            exact: dict[str, list[tuple[EntityType, str]]] = {}
            for value, found_type, eid in (await self.session.execute(exact_q)).all():
                exact.setdefault(value, []).append((found_type, eid))
            for key, r in requests.items():
                hits = [
                    eid for found_type, eid in exact.get(normalized[key], ()) if r.entity_type in (None, found_type)
                ]
                for eid in hits[:limit]:
                    _mark(key, eid, "name_exact")

        key_hits = await PostgresEntityNameKeyRepository(self.session).candidates_many(
            {key: (entity_keys(r.name), r.entity_type) for key, r in requests.items() if normalized[key]},
            dataset_id=dataset_id,
            cross_dataset=cross_dataset,
            limit=limit,
        )
        for key, found in key_hits.items():
            for eid, key_types in found:
                for key_type in key_types:
                    _mark(key, eid, f"key:{key_type}")

        if dataset_id is not None and not cross_dataset:
            wanted = {key: (r.name, r.entity_type) for key, r in requests.items() if normalized[key]}
            for key, eid, score in await self._trigram_matches(wanted, dataset_id=dataset_id, limit=limit):
                _mark(key, eid, "trigram", max(0.0, min(1.0, float(score))))

        ids = {eid for found in acc.values() for eid in found}
        if not ids:
            return {}
        # Drop selector nodes that a trigram/ilike branch pulled in on their own
        # value; they are not name-resolution targets.
        summaries = {
            row.id: EntitySummary.model_validate(row)
            for row in (
                await self.session.execute(
                    select(EntityTable).where(EntityTable.id.in_(ids), EntityTable.entity_type != EntityType.SELECTOR)
                )
            ).scalars()
        }

        def _rank(item: tuple[str, dict]) -> tuple:
            tags = item[1]["blocked_by"]
            key_hits = sum(1 for t in tags if t.startswith("key:"))
            return ("selector" in tags, "name_exact" in tags, key_hits, item[1]["trigram"] or 0.0)

        out: dict[str, list[ResolutionCandidate]] = {}
        for key, found in acc.items():
            ranked = [
                ResolutionCandidate(
                    entity=summaries[eid], blocked_by=sorted(slot["blocked_by"]), trigram_score=slot["trigram"]
                )
                for eid, slot in sorted(found.items(), key=_rank, reverse=True)
                if eid in summaries
            ][:limit]
            if ranked:
                out[key] = ranked
        return out

    async def _trigram_matches(
        self, queries: dict[str, tuple[str, EntityType | None]], *, dataset_id: str, limit: int
    ) -> list[tuple[str, str, float]]:
        """`search_by_name` for many names: `(query key, entity id, trigram score)`, its order and cut.

        One query per entity type, the type written into the SQL so the planner can take that type's own
        trigram index (`TRIGRAM_INDEXED_TYPES`); a bound type would not let a generic plan use it.
        """
        by_type: dict[EntityType | None, list[str]] = {}
        for key, (_, entity_type) in queries.items():
            by_type.setdefault(entity_type, []).append(key)
        out: list[tuple[str, str, float]] = []
        for entity_type, keys in by_type.items():
            wanted = (
                func.unnest(
                    cast(keys, ARRAY(Text)), cast([normalize_name(queries[key][0]) for key in keys], ARRAY(Text))
                )
                .table_valued("key", "normalized")
                .render_derived(name="wanted")
            )
            name_match, rank, score = _name_search_terms(wanted.c.normalized)
            hit = select(EntityTable.id, score.label("score")).where(name_match, resolvable_in(dataset_id))
            if entity_type is not None:
                hit = hit.where(EntityTable.entity_type == literal_column(f"'{entity_type.name}'"))
            hit = hit.order_by(desc(is_canonical_entity()), desc(rank), desc(score)).limit(limit).lateral("hit")
            rows = await self.session.execute(
                select(wanted.c.key, hit.c.id, hit.c.score).select_from(wanted.join(hit, true()))
            )
            out += [(key, eid, value) for key, eid, value in rows.all()]
        return out

    async def owned_selectors(self, entity_ids: list[str]) -> list[OwnedSelector]:
        """Every selector linked by `has_selector` out of `entity_ids`."""
        if not entity_ids:
            return []
        rows = await self.session.execute(
            select(
                EntityRelationshipTable.src_entity_id,
                EntityTable.id,
                EntityTable.display_name,
                SelectorTable.selector_type,
                SelectorTable.normalized_value,
            )
            .join(EntityTable, EntityTable.id == EntityRelationshipTable.dst_entity_id)
            .join(SelectorTable, SelectorTable.entity_id == EntityTable.id)
            .where(
                EntityRelationshipTable.src_entity_id.in_(entity_ids),
                EntityRelationshipTable.relationship_type == RelationshipType.HAS_SELECTOR,
            )
            .order_by(EntityTable.display_name)
        )
        return [
            OwnedSelector(
                owner_id=owner_id,
                selector_id=selector_id,
                display_name=display_name,
                selector_type=selector_type,
                normalized_value=normalized_value,
            )
            for owner_id, selector_id, display_name, selector_type, normalized_value in rows.all()
        ]

    async def search_by_selector(
        self,
        *,
        dataset_id: str | None,
        normalized_value: str,
        selector_type: SelectorType | None = None,
        is_any_dataset: bool = False,
    ) -> Entity | None:
        """Exact lookup of the entity owning a normalized selector value.

        A ``dataset_id`` matches a selector seen in that dataset; ``None`` or ``is_any_dataset`` matches any.
        """
        where = [SelectorTable.normalized_value == normalized_value]
        if dataset_id is not None and not is_any_dataset:
            where.append(SelectorTable.dataset_ids.contains([dataset_id]))
        if selector_type:
            where.append(SelectorTable.selector_type == selector_type)
        stmt = (
            select(EntityTable, SelectorTable.selector_type, SelectorTable.selector_subtype, SelectorTable.region_hint)
            .join(SelectorTable, SelectorTable.entity_id == EntityTable.id)
            .where(*where)
            .order_by(EntityTable.date_created)
            .limit(1)
        )
        row = (await self.session.execute(stmt)).first()
        return _entity_with_selector(row) if row else None

    async def same_phone(self, entity_id: str, *, min_digits: int = 7) -> list[Entity]:
        """Other phone selectors that are this number written differently: with or without its country code.

        `normalize_phone` keeps a number's national digits when the text doesn't state its country
        (`2158952372`), so the same phone can also exist as `+12158952372`. Matches either way round on
        the trailing digits (at least `min_digits`); never guesses a country.
        """
        value = await self.session.scalar(
            select(SelectorTable.normalized_value).where(
                SelectorTable.entity_id == entity_id, SelectorTable.selector_type == SelectorType.PHONE
            )
        )
        if not value:
            return []
        digits = value.lstrip("+")
        suffixes = [digits[i:] for i in range(1, len(digits) - min_digits + 1)]
        reversed_value = func.reverse(SelectorTable.normalized_value)
        ends_with_mine = reversed_value.like(func.reverse(literal(digits)).concat("%"))
        rows = await self.session.execute(
            select(EntityTable, SelectorTable.selector_type, SelectorTable.selector_subtype, SelectorTable.region_hint)
            .join(SelectorTable, SelectorTable.entity_id == EntityTable.id)
            .where(
                SelectorTable.selector_type == SelectorType.PHONE,
                SelectorTable.entity_id != entity_id,
                SelectorTable.normalized_value != value,
                or_(ends_with_mine, SelectorTable.normalized_value.in_([*suffixes, *("+" + x for x in suffixes)])),
            )
            .order_by(EntityTable.display_name)
            .limit(50)
        )
        return [_entity_with_selector(row) for row in rows]

    async def get_or_create_selector(
        self,
        *,
        dataset_ids: list[str],
        selector_type: SelectorType,
        raw_value: str,
        normalized_value: str,
        selector_subtype: SelectorSubtype | None = None,
        region_hint: str | None = None,
        display_name: str | None = None,
        attributes: dict[str, str] | None = None,
    ) -> tuple[Entity, bool]:
        """Return the entity for a normalized selector value, creating it if absent.

        A selector is an exact key, so it is one entity shared by every dataset it is seen in: a hit gains
        `dataset_ids` (at least one) in its own. On a hit, new ``attributes`` keys are merged onto the detail.

        Returns (entity, created).

        Raises:
            ValueError: `dataset_ids` is empty.
        """
        if not dataset_ids:
            raise ValueError("a selector belongs to at least one dataset")
        existing = await self.search_by_selector(
            dataset_id=None, normalized_value=normalized_value, selector_type=selector_type
        )
        if existing:
            if missing := [d for d in dataset_ids if d not in existing.dataset_ids]:
                await add_entity_datasets(self.session, entity_ids=[existing.id], dataset_ids=missing)
                existing.dataset_ids = [*existing.dataset_ids, *missing]
            if attributes:
                await self.session.execute(
                    update(SelectorTable)
                    .where(SelectorTable.entity_id == existing.id)
                    .values(attributes=SelectorTable.attributes.op("||")(attributes))
                )
            return existing, False

        entity = await self.create_entity(
            EntityCreate(
                dataset_ids=dataset_ids,
                entity_type=EntityType.SELECTOR,
                display_name=display_name or raw_value,
            ),
            detail=SelectorCreate(
                entity_id="",  # set to the new entity id inside create_entity
                dataset_ids=dataset_ids,
                selector_type=selector_type,
                selector_subtype=selector_subtype,
                raw_value=raw_value,
                normalized_value=normalized_value,
                region_hint=region_hint,
                attributes=attributes or {},
            ),
        )
        return entity, True

    async def get_or_create_selectors(self, selectors: Sequence[SelectorCreate]) -> dict[tuple[SelectorType, str], str]:
        """`get_or_create_selector` for many at once: one read, then one write of each kind. Does not commit.

        Each `(selector_type, normalized_value)` keeps its first spelling here; `entity_id` on the inputs is
        ignored. A hit gains the input's `dataset_ids` and merges its `attributes`; a miss becomes an entity
        named by its normalized value. Selectors have no name keys, so none are written.

        Returns:
            The entity id per `(selector_type, normalized_value)`.
        """
        wanted: dict[tuple[SelectorType, str], SelectorCreate] = {}
        for selector in selectors:
            wanted.setdefault((selector.selector_type, selector.normalized_value), selector)
        found: dict[tuple[SelectorType, str], tuple[str, list[str]]] = {}
        values = sorted({value for _, value in wanted})
        for start in range(0, len(values), _SELECTOR_LOOKUP_CHUNK):
            rows = await self.session.execute(
                select(
                    SelectorTable.selector_type,
                    SelectorTable.normalized_value,
                    SelectorTable.entity_id,
                    EntityTable.dataset_ids,
                )
                .join(EntityTable, EntityTable.id == SelectorTable.entity_id)
                .where(SelectorTable.normalized_value.in_(values[start : start + _SELECTOR_LOOKUP_CHUNK]))
            )
            found |= {(t, v): (entity_id, list(ds)) for t, v, entity_id, ds in rows if (t, v) in wanted}

        missing_by_datasets: dict[tuple[str, ...], list[str]] = {}
        merges: list[tuple[str, dict[str, str]]] = []
        for key, (entity_id, dataset_ids) in found.items():
            selector = wanted[key]
            if missing := tuple(d for d in selector.dataset_ids if d not in dataset_ids):
                missing_by_datasets.setdefault(missing, []).append(entity_id)
            if selector.attributes:
                merges.append((entity_id, selector.attributes))
        for missing, entity_ids in missing_by_datasets.items():
            await add_entity_datasets(self.session, entity_ids=entity_ids, dataset_ids=list(missing))
        if merges:
            await self.session.execute(
                text(_MERGE_SELECTOR_ATTRIBUTES_SQL),
                {"ids": [entity_id for entity_id, _ in merges], "attrs": [json.dumps(a) for _, a in merges]},
            )

        new = {key: selector for key, selector in wanted.items() if key not in found}
        rows = {
            key: _new_entity_row(
                EntityCreate(
                    dataset_ids=selector.dataset_ids,
                    entity_type=EntityType.SELECTOR,
                    display_name=selector.normalized_value,
                ),
                has_detail=True,
            )
            for key, selector in new.items()
        }
        if rows:
            self.session.add_all(rows.values())
            await self.session.flush()
            self.session.add_all(
                SelectorTable(**strip_null_bytes(selector.model_dump(by_alias=False) | {"entity_id": rows[key].id}))
                for key, selector in new.items()
            )
            await self.session.flush()
        return {key: entity_id for key, (entity_id, _) in found.items()} | {key: row.id for key, row in rows.items()}

    async def promote_entity(self, entity_id: str, *, reviewed_by: str | None = None) -> Entity | None:
        """Verify an entity: an analyst says it is real, so it is canonical and verified, keeping its id.

        A person becomes dataset-agnostic (one person across every dataset), gets a person page and
        becomes a merge target. Resolution never changes a verified entity.
        """
        row = await self.session.get(EntityTable, entity_id)
        if row is None:
            return None
        row.is_provisional = False
        row.is_verified = True
        # "a new entity" answers its merge proposals: none of those
        await self.session.execute(
            update(EntityMatchTable)
            .where(
                EntityMatchTable.provisional_entity_id == entity_id,
                EntityMatchTable.status == EntityMatchStatus.PENDING,
            )
            .values(
                status=EntityMatchStatus.REJECTED,
                reviewed_by=reviewed_by,
                reviewed_at=func.now(),
                decision_source=DecisionSource.ANALYST.value,
            )
        )
        entity = Entity.model_validate(row)
        await self.session.flush()
        return entity

    async def retype_entity(self, entity_id: str, entity_type: EntityType) -> dict[str, int] | None:
        """Change an auto-created entity's type, for good (`is_type_set`). None if it's missing.

        Its name mentions take the new type, its name keys are rebuilt, its detail row is swapped for
        the new type's, and edges and suggested edges the new type can't have (a person's
        `member_of` on an organization) are deleted, as are pending merges with entities of another type.

        Raises:
            ValueError: if the entity isn't auto-created or the type is a selector.
        """
        row = await self.session.get(EntityTable, entity_id)
        if row is None:
            return None
        if not row.is_provisional:
            raise ValueError(f"{row.display_name} is verified; only auto-created entities can change type")
        if entity_type not in _RETYPE_TARGETS:
            raise ValueError(
                "an auto-created entity can only become a person, organization, product, group or location"
            )
        if row.entity_type == entity_type:
            return {"mentions": 0, "edges_removed": 0}

        if row.entity_type == EntityType.ORGANIZATION:
            await self.session.execute(delete(OrganizationTable).where(OrganizationTable.entity_id == entity_id))
        if row.entity_type == EntityType.GROUP:
            await self.session.execute(delete(GroupTable).where(GroupTable.entity_id == entity_id))
        if row.entity_type == EntityType.PERSON:
            row.person_id = None
            await self.session.flush()
            await self.session.execute(delete(PersonTable).where(PersonTable.id == entity_id))
        row.entity_type = entity_type
        row.is_type_set = True
        if entity_type == EntityType.ORGANIZATION:
            self.session.add(OrganizationTable(entity_id=entity_id))
        elif entity_type == EntityType.PERSON:
            self.session.add(PersonTable(id=entity_id))
            await self.session.flush()
            row.person_id = entity_id
        elif entity_type == EntityType.GROUP:
            self.session.add(
                GroupTable(entity_id=entity_id, dataset_ids=list(row.dataset_ids), kind=GroupKind.CLUB, key=entity_id)
            )
        await refresh_entity_name_keys(
            self.session,
            entity_id=entity_id,
            entity_type=entity_type,
            display_name=row.display_name,
            aliases=row.aliases or [],
        )
        mentions = await self.session.execute(
            update(MentionTable)
            .where(MentionTable.entity_id == entity_id, MentionTable.entity_attribute == "name")
            .values(entity_type=entity_type)
        )

        edges_removed = await self._delete_invalid_edges(entity_id, entity_type, EntityRelationshipTable)
        await self._delete_invalid_edges(
            entity_id,
            entity_type,
            EntityRelationshipCandidateTable,
            EntityRelationshipCandidateTable.status == RelationshipCandidateStatus.PENDING,
        )
        other = aliased(EntityTable)
        await self.session.execute(
            delete(EntityMatchTable).where(
                EntityMatchTable.status == EntityMatchStatus.PENDING,
                or_(
                    and_(
                        EntityMatchTable.provisional_entity_id == entity_id,
                        exists().where(other.id == EntityMatchTable.entity_id, other.entity_type != entity_type),
                    ),
                    and_(
                        EntityMatchTable.entity_id == entity_id,
                        exists().where(
                            other.id == EntityMatchTable.provisional_entity_id, other.entity_type != entity_type
                        ),
                    ),
                ),
            )
        )
        await self.session.flush()
        return {"mentions": affected_rows(mentions), "edges_removed": edges_removed}

    async def _delete_invalid_edges(
        self,
        entity_id: str,
        entity_type: EntityType,
        table: type[EntityRelationshipTable] | type[EntityRelationshipCandidateTable],
        *where: ColumnElement[bool],
    ) -> int:
        """Delete the entity's edges (or suggested edges) that one of `entity_type` can't have; no commit."""
        other = aliased(EntityTable)
        edges = await self.session.execute(
            select(table.id, table.relationship_type, table.src_entity_id, other.entity_type)
            .join(
                other,
                other.id == case((table.src_entity_id == entity_id, table.dst_entity_id), else_=table.src_entity_id),
            )
            .where(or_(table.src_entity_id == entity_id, table.dst_entity_id == entity_id), *where)
        )
        invalid = []
        for edge_id, relationship_type, src_id, other_type in edges:
            src_type, dst_type = (entity_type, other_type) if src_id == entity_id else (other_type, entity_type)
            try:
                validate_relationship(relationship_type=relationship_type, src_type=src_type, dst_type=dst_type)
            except ValueError:
                invalid.append(edge_id)
        if invalid:
            await self.session.execute(delete(table).where(table.id.in_(invalid)))
        return len(invalid)

    async def merge_entities(
        self, *, canonical_id: str, provisional_id: str, choices: dict[str, object] | None = None
    ) -> dict[str, int]:
        """Fold the provisional entity into the canonical one through the one merge (`fold_entity`).

        Returns per-table moved counts.

        Raises:
            ValueError: if the ids are equal, either entity is missing, or the types differ.
            MergeConflictError: a person's date of birth or sex differ and `choices` doesn't settle them.
        """
        moved = await fold_entity(self.session, source_id=provisional_id, target_id=canonical_id, choices=choices)
        return moved

    async def update_detail(
        self,
        entity_id: str,
        data: OrganizationUpdate | LocationUpdate | SelectorUpdate | VehicleUpdate,
    ) -> dict | None:
        """Patch the type-specific detail row for an entity, returning the fresh detail dict.

        Only organization / location / selector / vehicle details are editable here; person
        details are edited through the persons API.
        """
        entity = await self.get_entity(entity_id)
        if entity is None:
            return None
        detail_table = _DETAIL_TABLE.get(entity.entity_type)
        if detail_table is None:
            return None
        patch = strip_null_bytes(data.model_dump(exclude_unset=True, by_alias=False))
        if entity.entity_type == EntityType.LOCATION:
            patch = with_shape(patch)
        if entity.entity_type == EntityType.ORGANIZATION:
            # Most organizations are auto-created without a detail row -- create it on first edit.
            insert_stmt = pg_insert(OrganizationTable).values(entity_id=entity_id, **patch)
            await self.session.execute(
                insert_stmt.on_conflict_do_update(index_elements=["entity_id"], set_=patch)
                if patch
                else insert_stmt.on_conflict_do_nothing(index_elements=["entity_id"])
            )
        elif patch:
            await self.session.execute(
                update(detail_table).where(_detail_key(entity.entity_type) == entity_id).values(**patch)
            )
        return await self._detail_dict(entity)

    async def set_organization_parent(
        self, entity_id: str, parent_id: str | None, *, reviewed_by: str | None = None
    ) -> None:
        """Make `entity_id` a unit of `parent_id`: its one `sub_org_of` edge (None detaches it).

        The edge is the only record of the hierarchy. It is manual, in the unit's datasets, and replaces any
        earlier parent.

        Raises:
            ValueError: the unit or parent isn't an organization, they are the same, or the parent sits below it.
        """
        unit = await self.get_entity(entity_id)
        if unit is None or unit.entity_type != EntityType.ORGANIZATION:
            raise ValueError("Only an organization can be a unit of another")
        await self._check_parent(entity_id, parent_id)
        await self.session.execute(
            delete(EntityRelationshipTable).where(
                EntityRelationshipTable.src_entity_id == entity_id,
                EntityRelationshipTable.relationship_type == RelationshipType.SUB_ORG_OF,
            )
        )
        if parent_id is not None:
            self.session.add(
                EntityRelationshipTable(
                    dataset_ids=list(unit.dataset_ids),
                    src_entity_id=entity_id,
                    dst_entity_id=parent_id,
                    relationship_type=RelationshipType.SUB_ORG_OF,
                    directed=True,
                    source=RelationshipSource.MANUAL,
                    attributes={},
                    reviewed_by=reviewed_by,
                    date_reviewed=datetime.now(UTC) if reviewed_by else None,
                )
            )
        await self.session.flush()

    async def move_people(
        self, relationship_ids: list[str], *, organization_id: str, reviewed_by: str | None
    ) -> MovePeopleResult:
        """Point people's `employed_by` / `member_of` links at `organization_id`, another organization in the same chart.

        The role and other attributes carry over and the mover is stamped as reviewer; sources keep showing
        because a link's evidence also counts mentions of its organization's parent organizations. A person who
        already holds the same link there keeps one link, the attributes combined.
        """
        chart = {node.entity.id for node in (await self.organization_tree(organization_id)).nodes}
        links = (
            await self.session.execute(
                select(EntityRelationshipTable).where(EntityRelationshipTable.id.in_(relationship_ids))
            )
        ).scalars()
        found: dict[str, EntityRelationshipTable] = {link.id: link for link in links}
        skipped: list[MovePeopleSkipped] = []
        for relationship_id in dict.fromkeys(relationship_ids):
            link = found.get(relationship_id)
            reason = (
                "No such link"
                if link is None
                else "Only employment and membership links move"
                if link.relationship_type not in (RelationshipType.EMPLOYED_BY, RelationshipType.MEMBER_OF)
                else "Its organization is in another chart"
                if link.dst_entity_id not in chart
                else None
            )
            if reason or link is None:
                skipped.append(MovePeopleSkipped(relationship_id=relationship_id, reason=reason or "No such link"))
                continue
            if link.dst_entity_id == organization_id:
                continue
            existing = await self.session.scalar(
                select(EntityRelationshipTable).where(
                    EntityRelationshipTable.src_entity_id == link.src_entity_id,
                    EntityRelationshipTable.dst_entity_id == organization_id,
                    EntityRelationshipTable.relationship_type == link.relationship_type,
                )
            )
            stamp = {"reviewed_by": reviewed_by, "date_reviewed": datetime.now(UTC)}
            if existing is None:
                await self.session.execute(
                    update(EntityRelationshipTable)
                    .where(EntityRelationshipTable.id == link.id)
                    .values(dst_entity_id=organization_id, **stamp)
                )
            else:
                await self.session.execute(
                    update(EntityRelationshipTable)
                    .where(EntityRelationshipTable.id == existing.id)
                    .values(
                        attributes={**(link.attributes or {}), **(existing.attributes or {})},
                        dataset_ids=sorted({*existing.dataset_ids, *link.dataset_ids}),
                        **stamp,
                    )
                )
                await self.session.execute(delete(EntityRelationshipTable).where(EntityRelationshipTable.id == link.id))
        return MovePeopleResult(moved=len(dict.fromkeys(relationship_ids)) - len(skipped), skipped=skipped)

    async def settle_parent_suggestions(self, entity_id: str, parent_id: str | None, *, reviewed_by: str) -> None:
        """An analyst placed `entity_id` by hand: its pending `sub_org_of` suggestions are answered.

        The one naming `parent_id` is confirmed, every other one rejected (None: top level, all rejected).
        """
        pending = (
            EntityRelationshipCandidateTable.src_entity_id == entity_id,
            EntityRelationshipCandidateTable.relationship_type == RelationshipType.SUB_ORG_OF,
            EntityRelationshipCandidateTable.status == RelationshipCandidateStatus.PENDING,
        )
        for agrees in (True, False):
            same = EntityRelationshipCandidateTable.dst_entity_id == parent_id
            await self.session.execute(
                update(EntityRelationshipCandidateTable)
                .where(*pending, same if agrees else ~same)
                .values(
                    status=RelationshipCandidateStatus.CONFIRMED if agrees else RelationshipCandidateStatus.REJECTED,
                    reviewed_by=reviewed_by,
                    reviewed_at=datetime.now(UTC),
                )
            )

    async def _check_parent(self, entity_id: str, parent_id: str | None) -> None:
        """Reject a parent that isn't an organization, is the org itself, or sits below it."""
        if parent_id is None:
            return
        if parent_id == entity_id:
            raise ValueError("An organization can't be its own parent")
        parent = await self.get_entity(parent_id)
        if parent is None or parent.entity_type != EntityType.ORGANIZATION:
            raise ValueError("The parent must be an organization")
        seen, current = {entity_id}, parent_id
        while current is not None:
            if current in seen:
                raise ValueError("That parent is already below this organization")
            seen.add(current)
            current = await self.session.scalar(
                select(EntityRelationshipTable.dst_entity_id).where(
                    EntityRelationshipTable.src_entity_id == current,
                    EntityRelationshipTable.relationship_type == RelationshipType.SUB_ORG_OF,
                )
            )

    async def organization_structure(self, entity_id: str, *, limit: int = 200) -> OrganizationStructure:
        """Parent chain, sub-units, locations and people of an organization, read from its edges."""
        ancestors: list[EntitySummary] = []
        seen, current = {entity_id}, entity_id
        while True:
            parent = await self.session.scalar(
                select(EntityTable)
                .join(EntityRelationshipTable, EntityRelationshipTable.dst_entity_id == EntityTable.id)
                .where(
                    EntityRelationshipTable.src_entity_id == current,
                    EntityRelationshipTable.relationship_type == RelationshipType.SUB_ORG_OF,
                )
                .order_by(EntityTable.id)
                .limit(1)
            )
            if parent is None or parent.id in seen:
                break
            ancestors.append(EntitySummary.model_validate(parent))
            seen.add(parent.id)
            current = parent.id

        async def linked(*, outgoing: bool, types: list[RelationshipType]):
            near, far = (
                (EntityRelationshipTable.src_entity_id, EntityRelationshipTable.dst_entity_id)
                if outgoing
                else (EntityRelationshipTable.dst_entity_id, EntityRelationshipTable.src_entity_id)
            )
            rows = await self.session.execute(
                select(EntityTable, EntityRelationshipTable.relationship_type, EntityRelationshipTable.attributes)
                .join(EntityRelationshipTable, far == EntityTable.id)
                .where(near == entity_id, EntityRelationshipTable.relationship_type.in_(types))
                .order_by(EntityTable.display_name.collate("C"), EntityTable.id, EntityRelationshipTable.id)
                .limit(limit)
            )
            return rows.all()

        children = await linked(outgoing=False, types=[RelationshipType.SUB_ORG_OF])
        locations = await linked(outgoing=True, types=[RelationshipType.LOCATED_IN])
        members = await linked(outgoing=False, types=[RelationshipType.EMPLOYED_BY, RelationshipType.MEMBER_OF])
        return OrganizationStructure(
            ancestors=ancestors,
            children=[EntitySummary.model_validate(e) for e, _, _ in children],
            locations=[EntitySummary.model_validate(e) for e, _, _ in locations],
            members=[
                OrganizationMember(
                    entity=EntitySummary.model_validate(e), relationship_type=rt, role=(attrs or {}).get("role")
                )
                for e, rt, attrs in members
            ],
        )

    async def _top_organization(self, entity_id: str) -> str:
        """Walk `sub_org_of` up to the top-most ancestor (cycle-safe)."""
        seen, current = {entity_id}, entity_id
        while True:
            parent_id = await self.session.scalar(
                select(EntityRelationshipTable.dst_entity_id)
                .where(
                    EntityRelationshipTable.src_entity_id == current,
                    EntityRelationshipTable.relationship_type == RelationshipType.SUB_ORG_OF,
                )
                .order_by(EntityRelationshipTable.dst_entity_id)
                .limit(1)
            )
            if parent_id is None or parent_id in seen:
                return current
            seen.add(parent_id)
            current = parent_id

    def _organization_subtree(self, root_id: str, *, include_suggested: bool = False):
        """Recursive CTE of `(id, parent_id, suggestion_id)`: `root_id` and every unit `sub_org_of` it, transitively.

        With `include_suggested`, pending `sub_org_of` suggestions count as links too (`suggestion_id` set),
        so a proposed division and the department proposed under it both appear.
        """
        rel, candidate = EntityRelationshipTable, EntityRelationshipCandidateTable
        no_suggestion = literal(None, type_=EntityTable.id.type)
        links = select(
            rel.src_entity_id.label("child"), rel.dst_entity_id.label("parent"), no_suggestion.label("suggestion_id")
        ).where(rel.relationship_type == RelationshipType.SUB_ORG_OF)
        if include_suggested:
            links = union_all(
                links,
                select(candidate.src_entity_id, candidate.dst_entity_id, candidate.id).where(
                    candidate.relationship_type == RelationshipType.SUB_ORG_OF,
                    candidate.status == RelationshipCandidateStatus.PENDING,
                ),
            )
        links = links.subquery("org_link")
        tree = select(
            literal(root_id).label("id"), no_suggestion.label("parent_id"), no_suggestion.label("suggestion_id")
        ).cte("org_subtree", recursive=True)
        return tree.union(
            select(links.c.child, links.c.parent, links.c.suggestion_id).join(tree, links.c.parent == tree.c.id)
        )

    def _person_org_edges(self, unit_ids, *, dataset_ids: list[str] | None = None):
        """Every person<->organization edge touching `unit_ids`, either direction, as `(rel_id, person_id, unit_id)`.

        With `dataset_ids`, only edges found in those datasets (see `_edge_in_datasets`).
        """
        person = EntityTable.__table__.alias("edge_person")
        rel = EntityRelationshipTable

        def leg(person_col, unit_col):  # noqa: ANN202
            where = [unit_col.in_(unit_ids), person.c.entity_type == EntityType.PERSON]
            if dataset_ids:
                where.append(_edge_in_datasets(rel, person.c, dataset_ids))
            return (
                select(rel.id.label("rel_id"), person_col.label("person_id"), unit_col.label("unit_id"))
                .join(person, person.c.id == person_col)
                .where(*where)
            )

        return union_all(leg(rel.src_entity_id, rel.dst_entity_id), leg(rel.dst_entity_id, rel.src_entity_id)).subquery(
            "person_org_edge"
        )

    async def organization_tree(self, entity_id: str, *, dataset_ids: list[str] | None = None) -> OrganizationTree:
        """The hierarchy `entity_id` belongs to, rooted at its top-most ancestor, with per-unit people counts."""
        root_id = await self._top_organization(entity_id)
        tree = self._organization_subtree(root_id, include_suggested=True)
        rows = (
            await self.session.execute(
                select(EntityTable, tree.c.parent_id, tree.c.suggestion_id)
                .join(tree, tree.c.id == EntityTable.id)
                # a confirmed parent wins over a suggested one
                .order_by(
                    tree.c.suggestion_id.is_not(None),
                    EntityTable.display_name_normalized.collate("C"),
                    EntityTable.id,
                    tree.c.parent_id.collate("C").nulls_first(),
                    tree.c.suggestion_id.collate("C").nulls_first(),
                )
            )
        ).all()
        edges = self._person_org_edges(select(tree.c.id), dataset_ids=dataset_ids)
        is_member = EntityRelationshipTable.relationship_type.in_(MEMBERSHIP_RELATIONSHIPS)
        counts = {
            unit_id: (members, connected)
            for unit_id, members, connected in (
                await self.session.execute(
                    select(
                        edges.c.unit_id,
                        func.count(distinct(case((is_member, edges.c.person_id)))),
                        func.count(distinct(case((~is_member, edges.c.person_id)))),
                    )
                    .join(EntityRelationshipTable, EntityRelationshipTable.id == edges.c.rel_id)
                    .group_by(edges.c.unit_id)
                )
            ).all()
        }
        seen: set[str] = set()
        nodes = []
        for entity, parent_id, suggestion_id in rows:
            if entity.id in seen:  # a unit reachable twice keeps its first parent
                continue
            seen.add(entity.id)
            members, connected = counts.get(entity.id, (0, 0))
            nodes.append(
                OrganizationTreeNode(
                    entity=EntitySummary.model_validate(entity),
                    parent_id=parent_id,
                    suggestion_id=suggestion_id,
                    tags=list(entity.tags or []),
                    member_count=members,
                    connected_count=connected,
                )
            )
        result = OrganizationTree(root_id=root_id, nodes=nodes)
        if not dataset_ids:
            return result
        scope = set(dataset_ids)
        in_scope = {entity.id for entity, *_ in rows if scope & set(entity.dataset_ids)}
        return scope_tree(result, in_scope=in_scope, entity_id=entity_id)

    async def organization_people(
        self, entity_id: str, request: OrganizationPeopleParameters
    ) -> PaginatedOrganizationPeople:
        """People on an organization unit (and, optionally, every unit below it), one row per edge."""
        unit_ids = (
            select(self._organization_subtree(entity_id).c.id)
            if request.include_sub_units
            else select(literal(entity_id))
        )
        edges = self._person_org_edges(unit_ids, dataset_ids=request.dataset_ids)
        rel = EntityRelationshipTable
        person = EntityTable.__table__.alias("person")
        unit = EntityTable.__table__.alias("unit")
        role = rel.attributes["role"].astext
        mention_where = [MentionTable.entity_id == person.c.id]
        if request.dataset_ids:
            mention_where.append(MentionTable.dataset_ids.overlap(request.dataset_ids))
        mention_count = select(func.count()).where(*mention_where).correlate(person).scalar_subquery()
        file_count = (
            select(func.count(distinct(mention_source()))).where(*mention_where).correlate(person).scalar_subquery()
        )

        where = []
        if request.relationship_types:
            where.append(rel.relationship_type.in_(request.relationship_types))
        if request.sources:
            where.append(rel.source.in_(request.sources))
        if request.query:
            where.append(person.c.display_name.ilike(contains_pattern(request.query)))
        if request.role:
            where.append(role.ilike(contains_pattern(request.role)))
        if request.unit:
            where.append(unit.c.display_name.ilike(contains_pattern(request.unit)))
        if request.is_verified is not None:
            where.append(person.c.is_verified == request.is_verified)

        base = (
            select(
                rel,
                *(person.c[c].label(f"p_{c}") for c in _SUMMARY_COLUMNS),
                *(unit.c[c].label(f"u_{c}") for c in _SUMMARY_COLUMNS),
                mention_count.label("mention_count"),
                file_count.label("file_count"),
            )
            .join(edges, edges.c.rel_id == rel.id)
            .join(person, person.c.id == edges.c.person_id)
            .join(unit, unit.c.id == edges.c.unit_id)
            .where(*where)
        )
        total = await self.session.scalar(select(func.count()).select_from(base.subquery()))
        sort_column = {
            OrganizationPeopleSortField.DISPLAY_NAME: person.c.display_name_normalized.collate("C"),
            OrganizationPeopleSortField.ROLE: role.collate("C"),
            OrganizationPeopleSortField.UNIT: unit.c.display_name_normalized.collate("C"),
            OrganizationPeopleSortField.RELATIONSHIP_TYPE: rel.relationship_type.collate("C"),
            OrganizationPeopleSortField.SOURCE: rel.source.collate("C"),
            OrganizationPeopleSortField.MENTION_COUNT: mention_count,
            OrganizationPeopleSortField.FILE_COUNT: file_count,
            OrganizationPeopleSortField.DATE_OBSERVED_END: rel.date_observed_end,
        }[request.sort_by]
        order = (
            desc(sort_column).nulls_last() if request.sort_order == SortOrder.DESC else asc(sort_column).nulls_last()
        )
        rows = (
            await self.session.execute(
                base.order_by(order, person.c.display_name_normalized.collate("C"), rel.id)
                .offset(request.offset)
                .limit(request.limit)
            )
        ).all()
        data = [
            OrganizationPerson(
                relationship_id=r.EntityRelationshipTable.id,
                person=_summary(r, "p_"),
                unit=_summary(r, "u_"),
                relationship_type=r.EntityRelationshipTable.relationship_type,
                affiliation=(
                    OrganizationAffiliation.MEMBER
                    if r.EntityRelationshipTable.relationship_type in MEMBERSHIP_RELATIONSHIPS
                    else OrganizationAffiliation.CONNECTED
                ),
                role=(r.EntityRelationshipTable.attributes or {}).get("role"),
                source=r.EntityRelationshipTable.source,
                mention_count=r.mention_count,
                file_count=r.file_count,
                date_observed_start=r.EntityRelationshipTable.date_observed_start,
                date_observed_end=r.EntityRelationshipTable.date_observed_end,
            )
            for r in rows
        ]
        return PaginatedOrganizationPeople(total=total or 0, page=request.page, limit=request.limit, data=data)

    async def organization_suggestions(
        self, entity_id: str, *, dataset_ids: list[str] | None = None, limit: int = 100
    ) -> list[OrganizationSuggestion]:
        """Pending suggestions on this unit or anything below it (suggested units included), most confident first.

        People proposed as `employed_by` / `member_of` a unit, units proposed as `sub_org_of` one, and the
        parents this unit itself is proposed under.
        """
        candidate = EntityRelationshipCandidateTable
        member = EntityTable.__table__.alias("member")
        unit = EntityTable.__table__.alias("unit")
        scope = select(self._organization_subtree(entity_id, include_suggested=True).c.id)
        rows = (
            await self.session.execute(
                select(
                    candidate,
                    *(member.c[c].label(f"m_{c}") for c in _SUMMARY_COLUMNS),
                    *(unit.c[c].label(f"u_{c}") for c in _SUMMARY_COLUMNS),
                )
                .join(member, member.c.id == candidate.src_entity_id)
                .join(unit, unit.c.id == candidate.dst_entity_id)
                .where(
                    candidate.status == RelationshipCandidateStatus.PENDING,
                    or_(
                        candidate.dst_entity_id.in_(scope),
                        and_(
                            candidate.src_entity_id == entity_id,
                            candidate.relationship_type == RelationshipType.SUB_ORG_OF,
                        ),
                    ),
                    *([candidate.dataset_id.in_(dataset_ids)] if dataset_ids else []),
                    or_(
                        and_(
                            candidate.relationship_type.in_(MEMBERSHIP_RELATIONSHIPS),
                            member.c.entity_type == EntityType.PERSON,
                        ),
                        candidate.relationship_type == RelationshipType.SUB_ORG_OF,
                    ),
                )
                .order_by(desc(candidate.confidence), member.c.display_name_normalized.collate("C"), candidate.id)
                .limit(limit)
            )
        ).all()
        return [
            OrganizationSuggestion(
                candidate_id=row[0].id,
                entity=_summary(row, "m_"),
                unit=_summary(row, "u_"),
                relationship_type=row[0].relationship_type,
                method=row[0].method,
                role=(row[0].attributes or {}).get("role"),
                confidence=row[0].confidence,
                explanation=row[0].explanation,
            )
            for row in rows
        ]

    async def get_profile(self, entity_id: str) -> EntityProfile | None:
        """Assemble the aggregate dossier for one entity."""
        entity = await self.get_entity(entity_id)
        if entity is None:
            return None

        detail = await self._detail_dict(entity)

        found = (
            select(provenance_case().label("provenance"), mention_source().label("source"))
            .where(MentionTable.entity_id == entity_id)
            .subquery()
        )
        counts = (
            (
                await self.session.execute(
                    select(found.c.provenance, func.count(), func.count(distinct(found.c.source))).group_by(
                        found.c.provenance
                    )
                )
            )
            .tuples()
            .all()
        )
        mention_counts = {str(provenance): mentions for provenance, mentions, _ in counts}
        # The headline "Mentions" number: distinct files where the entity is
        # named in document text (NER). Header From/To/Cc are relationships, not
        # mentions; selector hits show under Selectors.
        file_count = next((files for provenance, _, files in counts if provenance == MentionProvenance.TEXT.value), 0)

        top_mentions_result = await self.session.execute(
            select(MentionTable)
            .where(MentionTable.entity_id == entity_id)
            .order_by(desc(MentionTable.date_created), MentionTable.id)
            .limit(5)
        )

        top_mentions = [Mention.model_validate(m) for m in top_mentions_result.scalars().all()]

        related_preview = await self.list_related(
            entity_id,
            RelatedEntitySearchParameters(sort=RelatedEntitySort.WEIGHT, limit=8, page=1),
        )
        selectors_preview = await self._related(
            entity_id,
            RelatedEntitySearchParameters(
                entity_type=EntityType.SELECTOR, sort=RelatedEntitySort.NAME, limit=12, page=1
            ),
            with_selector_counts=False,  # counted in full just below
        )
        selectors = [n.entity for n in selectors_preview.data]
        selector_mentions = await self._selector_mention_counts(selectors)

        face_ids: list[str] = []
        if entity.person_id:
            faces_result = await self.session.execute(
                select(FaceTable.id).where(FaceTable.person_id == entity.person_id).order_by(FaceTable.id)
            )
            face_ids = list(faces_result.scalars().all())

        return EntityProfile(
            entity=entity,
            detail=detail,
            selectors=selectors,
            selector_mentions=selector_mentions,
            mention_counts=mention_counts,
            file_count=file_count,
            related_entities=related_preview.data,
            related_total=related_preview.total,
            selector_total=selectors_preview.total,
            top_mentions=top_mentions,
            face_ids=face_ids,
        )

    async def list_selectors(self, entity_id: str, *, page: int, limit: int) -> PaginatedLinkedSelectorsResponse:
        """One page of the selectors linked to an entity, by name, with each one's usage counts."""
        found = await self._related(
            entity_id,
            RelatedEntitySearchParameters(
                entity_type=EntityType.SELECTOR, sort=RelatedEntitySort.NAME, limit=limit, page=page
            ),
            with_selector_counts=False,  # counted in full just below
        )
        selectors = [n.entity for n in found.data]
        return PaginatedLinkedSelectorsResponse(
            total=found.total,
            page=page,
            limit=limit,
            data=selectors,
            selector_mentions=await self._selector_mention_counts(selectors),
        )

    async def _selector_mention_counts(
        self, selectors: list[EntitySummary], *, with_sources: bool = True
    ) -> list[SelectorMention]:
        """For each linked selector, count mentions sharing its normalized value (any dataset, resolved or not)."""
        if not selectors:
            return []
        rows = (
            await self.session.execute(
                select(
                    SelectorTable.entity_id,
                    SelectorTable.selector_type,
                    SelectorTable.selector_subtype,
                    SelectorTable.normalized_value,
                ).where(SelectorTable.entity_id.in_([s.id for s in selectors]))
            )
        ).all()
        order = {s.id: index for index, s in enumerate(selectors)}
        rows = sorted(rows, key=lambda row: order[row.entity_id])
        values = [r.normalized_value for r in rows if r.normalized_value]
        by_value: dict[str, dict] = {}
        if values:
            is_from = or_(
                MentionTable.field_path.like("header.from%"),
                MentionTable.field_path.like("header.sender%"),
            )
            is_to = or_(
                MentionTable.field_path.like("header.to%"),
                MentionTable.field_path.like("header.cc%"),
                MentionTable.field_path.like("header.bcc%"),
            )
            count_rows = (
                await self.session.execute(
                    select(
                        MentionTable.normalized_value.label("value"),
                        func.count(MentionTable.id).label("mention_count"),
                        func.count(distinct(case((is_from, MentionTable.file_id)))).label("sent_files"),
                        func.count(distinct(case((is_to, MentionTable.file_id)))).label("received_files"),
                    )
                    .where(MentionTable.normalized_value.in_(values))
                    .group_by(MentionTable.normalized_value)
                )
            ).all()
            by_value = {
                r.value: {
                    "mention_count": r.mention_count,
                    "sent_count": r.sent_files,
                    "received_count": r.received_files,
                    "sources": [],
                }
                for r in count_rows
            }
            for source in await self._selector_sources(values) if with_sources else []:
                by_value[source.pop("value")]["sources"].append(SelectorSource.model_validate(source))
        return [
            SelectorMention(
                entity_id=r.entity_id,
                selector_type=r.selector_type,
                selector_subtype=r.selector_subtype,
                normalized_value=r.normalized_value,
                **by_value.get(r.normalized_value, {}),
            )
            for r in rows
        ]

    async def _selector_sources(self, values: list[str]) -> list[dict]:
        """Per value and extractor: distinct files (a text through its earliest copy), and the file when only one.

        Sender / recipient headers are left out: they are the sent / received counts.
        """
        sql = f"""
            WITH ms AS (
                SELECT m.normalized_value AS value, m.extractor, {source_sql()} AS source,
                       min(m.start_offset) FILTER (WHERE m.mentioned_type = 'EXTRACTED_TEXT') AS focus_offset
                FROM mention m
                WHERE m.normalized_value = ANY(cast(:values AS text[])) AND m.extractor IS NOT NULL
                  AND coalesce(m.field_path, '') !~ '^header\\.(from|sender|to|cc|bcc)'
                GROUP BY 1, 2, 3
            ), per AS (
                SELECT value, extractor, count(*) AS file_count, min(source) AS source, min(focus_offset) AS focus_offset
                FROM ms GROUP BY 1, 2
            )
            SELECT value, extractor AS source, file_count,
                   CASE WHEN file_count = 1 THEN {first_copy_sql("per.source")} END AS file_id,
                   CASE WHEN file_count = 1 THEN focus_offset END AS focus_offset
            FROM per
            ORDER BY file_count DESC, extractor
        """
        rows = await self.session.execute(text(sql), {"values": values})
        return [dict(row) for row in rows.mappings().all()]

    async def _detail_dict(self, entity: Entity) -> dict | None:
        return (await self.detail_dicts([entity])).get(entity.id)

    async def detail_dicts(self, entities: list[Entity]) -> dict[str, dict]:
        """Each entity's detail row (person, organization, location, selector, group) as a dict, by entity id."""
        details: dict[str, dict] = {}
        persons = {e.person_id: e.id for e in entities if e.entity_type == EntityType.PERSON and e.person_id}
        if persons:
            for row in (await self.session.execute(select(PersonTable).where(PersonTable.id.in_(persons)))).scalars():
                details[persons[row.id]] = {c.name: getattr(row, c.name) for c in row.__table__.columns}
        if events := [e.id for e in entities if e.entity_type == EntityType.EVENT]:
            for row in (await self.session.execute(select(EventTable).where(EventTable.id.in_(events)))).scalars():
                details[row.id] = {c.name: getattr(row, c.name) for c in row.__table__.columns}
        for entity_type, table in _DETAIL_TABLE.items():
            ids = [e.id for e in entities if e.entity_type == entity_type]
            if not ids:
                continue
            key = _detail_key(entity_type)
            for row in (await self.session.execute(select(table).where(key.in_(ids)))).scalars():
                detail = {c.name: getattr(row, c.name) for c in row.__table__.columns}
                if entity_type == EntityType.LOCATION:
                    geom = detail.pop("geom", None)
                    detail["geo_json"] = geom_to_geojson(geom).model_dump(mode="json") if geom is not None else None
                details[detail[key.name]] = detail
        return details

    async def list_related(
        self, entity_id: str, params: RelatedEntitySearchParameters
    ) -> PaginatedRelatedEntitiesResponse:
        """Paginated neighbours of an entity, each with its connecting edge (see `_related`)."""
        return await self._related(entity_id, params)

    async def _related(
        self, entity_id: str, params: RelatedEntitySearchParameters, *, with_selector_counts: bool = True
    ) -> PaginatedRelatedEntitiesResponse:
        """Paginated neighbours of an entity, each with its connecting edge.

        Unions the outbound and inbound legs so an edge surfaces regardless of which
        side this entity sits on -- undirected ones (e.g. `family_of`, stored
        with a canonical endpoint order) and both directions of `emailed`.
        """
        rel = EntityRelationshipTable
        low_signal = list(LOW_SIGNAL_RELATIONSHIPS)

        def _leg(neighbour_col, anchor_col, direction: str):
            stmt = select(
                neighbour_col.label("neighbour_id"),
                rel.id.label("relationship_id"),
                rel.date_observed_start.label("date_observed_start"),
                rel.date_observed_end.label("date_observed_end"),
                rel.relationship_type.label("relationship_type"),
                rel.attributes.label("attributes"),
                rel.weight.label("weight"),
                rel.date_created.label("date_created"),
                literal(direction).label("direction"),
            ).where(anchor_col == entity_id, rel.relationship_type.notin_(low_signal))
            if params.relationship_type is not None:
                stmt = stmt.where(rel.relationship_type == params.relationship_type)
            return stmt

        legs = []
        if params.direction in ("both", "out"):
            legs.append(_leg(rel.dst_entity_id, rel.src_entity_id, "out"))
        if params.direction in ("both", "in"):
            legs.append(_leg(rel.src_entity_id, rel.dst_entity_id, "in"))
        union_stmt = legs[0] if len(legs) == 1 else legs[0].union_all(*legs[1:])
        edges = union_stmt.subquery("edges")

        joined = select(
            edges.c.neighbour_id,
            edges.c.relationship_id,
            edges.c.date_observed_start,
            edges.c.date_observed_end,
            edges.c.relationship_type,
            edges.c.attributes,
            edges.c.weight,
            edges.c.date_created,
            edges.c.direction,
            EntityTable,
        ).join(EntityTable, EntityTable.id == edges.c.neighbour_id)
        if params.entity_type is not None:
            joined = joined.where(EntityTable.entity_type == params.entity_type)
        if params.exclude_entity_type is not None:
            joined = joined.where(EntityTable.entity_type != params.exclude_entity_type)

        total = (await self.session.execute(select(func.count()).select_from(joined.subquery()))).scalar_one()

        if params.sort == RelatedEntitySort.WEIGHT:
            primary = [desc(func.coalesce(edges.c.weight, 0.0)), asc(EntityTable.display_name_normalized.collate("C"))]
        elif params.sort == RelatedEntitySort.RECENT:
            primary = [desc(edges.c.date_created)]
        else:
            primary = [asc(EntityTable.display_name_normalized.collate("C"))]
        joined = joined.order_by(*primary, EntityTable.id, edges.c.direction, edges.c.relationship_type)
        joined = joined.offset((params.page - 1) * params.limit).limit(params.limit)

        rows = (await self.session.execute(joined)).all()
        neighbours = [
            RelatedEntity(
                relationship_id=row.relationship_id,
                date_observed_start=row.date_observed_start,
                date_observed_end=row.date_observed_end,
                relationship_type=self._coerce_relationship_type(row.relationship_type),
                direction=row.direction,
                attributes=row.attributes or {},
                entity=EntitySummary.model_validate(row[-1]),
                weight=int(row.weight) if row.weight is not None else None,
            )
            for row in rows
        ]

        selector_neighbours = [n.entity for n in neighbours if n.entity.entity_type == EntityType.SELECTOR]
        if selector_neighbours and with_selector_counts:
            counts = await self._selector_mention_counts(selector_neighbours, with_sources=False)
            detail = {c.entity_id: c for c in counts}
            for n in neighbours:
                match = detail.get(n.entity.id)
                if match is not None:
                    n.mention_count = match.mention_count
                    n.selector_type = match.selector_type
                    n.selector_subtype = match.selector_subtype
                    n.normalized_value = match.normalized_value

        return PaginatedRelatedEntitiesResponse(total=total, page=params.page, limit=params.limit, data=neighbours)

    @staticmethod
    def _coerce_relationship_type(value) -> RelationshipType:
        """A unioned subquery drops the Enum type, so the raw stored name comes back."""
        if isinstance(value, RelationshipType):
            return value
        try:
            return RelationshipType(value)
        except ValueError:
            return RelationshipType[value]
