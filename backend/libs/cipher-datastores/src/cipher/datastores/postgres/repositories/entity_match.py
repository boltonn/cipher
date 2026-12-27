from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import String, all_, and_, any_, asc, cast, delete, desc, func, or_, select, update
from sqlalchemy.dialects.postgresql import ARRAY, insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.entity_match import EntityMatchRepository
from cipher.datastores.postgres.repositories._merge import fold_entity
from cipher.datastores.postgres.repositories.emptied_entities import drop_emptied_entities
from cipher.datastores.postgres.repositories.mention_relationship import PostgresMentionRelationshipRepository
from cipher.datastores.postgres.tables.entity import EntityTable, is_canonical_entity
from cipher.datastores.postgres.tables.entity_match import EntityMatchTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.utils import affected_rows, engine_of, row_batches
from cipher.schemas._base.common import SortOrder
from cipher.schemas.graph.entity_match import (
    DecisionSource,
    EntityMatch,
    EntityMatchBatchItem,
    EntityMatchCreate,
    EntityMatchGroup,
    EntityMatchReview,
    EntityMatchSearchParameters,
    EntityMatchSortField,
    EntityMatchStatus,
    PaginatedEntityMatchesResponse,
    PaginatedEntityMatchGroupsResponse,
)
from cipher.schemas.graph.ontology import EntityType
from cipher.schemas.ingestion.enrichment import MergeRuleCount

# the types a recognized name mention can take
_NAME_TYPES = frozenset({EntityType.PERSON, EntityType.ORGANIZATION, EntityType.LOCATION})


class PostgresEntityMatchRepository(EntityMatchRepository):
    """Postgres datastore for candidate mention-to-entity resolutions."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_table(self):
        """Create the entity_match table using SQLAlchemy metadata."""
        async with engine_of(self.session).begin() as conn:
            await conn.run_sync(EntityMatchTable.metadata.create_all)

    async def create_match(self, match: EntityMatchCreate) -> EntityMatch:
        """Create a candidate resolution, returning the existing row if already proposed."""
        stmt = (
            pg_insert(EntityMatchTable)
            .values(**match.model_dump(by_alias=False))
            .on_conflict_do_nothing(constraint="uq_entity_match_mention_entity")
            .returning(EntityMatchTable)
        )
        result = await self.session.execute(stmt)
        await self.session.commit()
        row = result.scalar_one_or_none()
        if row:
            return EntityMatch.model_validate(row)
        existing = await self.session.execute(
            select(EntityMatchTable).where(
                EntityMatchTable.mention_id == match.mention_id,
                EntityMatchTable.entity_id == match.entity_id,
            )
        )
        return EntityMatch.model_validate(existing.scalar_one())

    async def create_matches_batch(self, matches: list[EntityMatchCreate]) -> int:
        """Bulk-propose candidate resolutions, ignoring any already proposed."""
        if not matches:
            return 0
        for batch in row_batches(EntityMatchTable, [m.model_dump(by_alias=False) for m in matches]):
            await self.session.execute(
                pg_insert(EntityMatchTable)
                .values(batch)
                .on_conflict_do_nothing(constraint="uq_entity_match_mention_entity")
            )
        await self.session.commit()
        return len(matches)

    async def create_name_group_matches(self, matches: list[EntityMatchCreate], *, confirmed: bool = False) -> None:
        """`create_name_group_match` for many rows in one statement per thousand; no commit.

        Each `(normalized_value, entity_id)` may appear once: one statement can't upsert a row twice.
        """
        for batch in row_batches(EntityMatchTable, [self._name_group_values(m, confirmed=confirmed) for m in matches]):
            stmt = pg_insert(EntityMatchTable).values(batch)
            refresh = ["similarity_score", "match_method", "explanation"]
            if confirmed:
                refresh += ["status", "reviewed_at", "decision_source"]
            await self.session.execute(
                stmt.on_conflict_do_update(
                    index_elements=["dataset_id", "normalized_value", "entity_id"],
                    index_where=EntityMatchTable.mention_id.is_(None) & EntityMatchTable.normalized_value.is_not(None),
                    set_={column: stmt.excluded[column] for column in refresh},
                    where=EntityMatchTable.reviewed_by.is_(None) & self._name_group_keep(confirmed=confirmed),
                )
            )

    @staticmethod
    def _name_group_values(match: EntityMatchCreate, *, confirmed: bool) -> dict:
        """A group-level row's columns; a `confirmed` row is stamped as the system's auto-resolve."""
        values = match.model_dump(by_alias=False, mode="json")
        if confirmed:
            values |= {
                "status": EntityMatchStatus.CONFIRMED.value,
                "reviewed_at": datetime.now(UTC),
                "decision_source": DecisionSource.SYSTEM_AUTO.value,
            }
        return values

    @staticmethod
    def _name_group_keep(*, confirmed: bool):  # noqa: ANN205
        """Rows a re-run may overwrite: a confirm overrides anything but a rejection; a proposal only a proposal."""
        if confirmed:
            return EntityMatchTable.status != EntityMatchStatus.REJECTED.value
        return EntityMatchTable.status == EntityMatchStatus.PENDING.value

    async def create_name_group_match(
        self, match: EntityMatchCreate, *, confirmed: bool = False, commit: bool = True
    ) -> None:
        """Propose (or auto-confirm) a group-level resolution for a whole name group.

        `match.mention_id` must be None and `match.normalized_value` set. A
        `confirmed` row is the audit trail for a system auto-resolve (the sweep
        has already attached the mentions); `reviewed_by` stays null and
        `explanation.band == 'auto'` is the "system did this" marker.

        Idempotent on `(dataset_id, normalized_value, entity_id)`. On a re-run:
        a `confirmed` row updates a still-open (`pending`) row to confirmed so an
        auto-resolved name doesn't linger in the queue; a `pending` proposal only
        refreshes the score/explanation of another still-`pending` row. An
        analyst decision (`confirmed`/`rejected` with `reviewed_by`) is never
        touched. ``commit=False`` leaves the commit to the caller.
        """
        values = match.model_dump(by_alias=False, mode="json")
        refresh = {"similarity_score": values["similarity_score"], "match_method": values["match_method"]}
        if "explanation" in values:
            refresh["explanation"] = values["explanation"]
        if confirmed:
            stamp = {
                "status": EntityMatchStatus.CONFIRMED.value,
                "reviewed_at": datetime.now(UTC),
                "decision_source": DecisionSource.SYSTEM_AUTO.value,
            }
            values.update(stamp)
            refresh.update(stamp)
            keep = EntityMatchTable.status != EntityMatchStatus.REJECTED.value
        else:
            keep = EntityMatchTable.status == EntityMatchStatus.PENDING.value

        stmt = (
            pg_insert(EntityMatchTable)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["dataset_id", "normalized_value", "entity_id"],
                index_where=EntityMatchTable.mention_id.is_(None) & EntityMatchTable.normalized_value.is_not(None),
                set_=refresh,
                where=(EntityMatchTable.reviewed_by.is_(None)) & keep,
            )
        )
        await self.session.execute(stmt)
        if commit:
            await self.session.commit()

    async def prune_name_group_pending(
        self, *, dataset_id: str, normalized_value: str, keep_entity_ids: set[str]
    ) -> int:
        """Drop stale `pending` group rows a re-run no longer proposes.

        A superseded proposal (the scorer now vetoes it, or ranks it out) is
        deleted, not rejected -- it was never an analyst decision, and keeping it
        as `rejected` would pollute calibration data. Analyst-reviewed rows
        (`reviewed_by` set) are always kept.
        """
        deleted = await self.prune_name_groups_pending(dataset_id=dataset_id, keep={normalized_value: keep_entity_ids})
        await self.session.commit()
        return deleted

    async def prune_name_groups_pending(self, *, dataset_id: str, keep: dict[str, set[str]]) -> int:
        """`prune_name_group_pending` for many names in one statement (``{name: entity ids to keep}``); no commit."""
        if not keep:
            return 0
        kept = [f"{name}\x1f{entity_id}" for name, entity_ids in keep.items() for entity_id in entity_ids]
        result = await self.session.execute(
            delete(EntityMatchTable).where(
                EntityMatchTable.dataset_id == dataset_id,
                EntityMatchTable.normalized_value == any_(cast(sorted(keep), ARRAY(String))),
                EntityMatchTable.mention_id.is_(None),
                EntityMatchTable.status == EntityMatchStatus.PENDING.value,
                EntityMatchTable.reviewed_by.is_(None),
                func.concat(EntityMatchTable.normalized_value, "\x1f", EntityMatchTable.entity_id)
                != all_(cast(kept, ARRAY(String))),
            )
        )
        return affected_rows(result)

    # --- entity->entity merge proposals (dedupe-entities) --------------------

    async def create_merge_match(self, match: EntityMatchCreate, *, commit: bool = True) -> None:
        """Propose merging a provisional entity into a canonical one.

        `match.provisional_entity_id` set; `mention_id` / `normalized_value` null.
        Idempotent on `(dataset_id, provisional_entity_id, entity_id)`; a re-run
        refreshes the score/explanation of a still-`pending` row and never
        touches an analyst decision. ``commit=False`` leaves the commit to the caller.
        """
        values = match.model_dump(
            by_alias=False, mode="json", exclude={"entity_name", "entity_type", "provisional_name"}
        )
        refresh = {"similarity_score": values["similarity_score"], "match_method": values["match_method"]}
        if "explanation" in values:
            refresh["explanation"] = values["explanation"]
        stmt = (
            pg_insert(EntityMatchTable)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["dataset_id", "provisional_entity_id", "entity_id"],
                index_where=EntityMatchTable.provisional_entity_id.is_not(None),
                set_=refresh,
                where=(EntityMatchTable.reviewed_by.is_(None))
                & (EntityMatchTable.status == EntityMatchStatus.PENDING.value),
            )
        )
        await self.session.execute(stmt)
        if commit:
            await self.session.commit()

    async def prune_merges_pending(self, *, dataset_id: str, keep: dict[str, set[str]]) -> int:
        """`prune_merge_pending` for many auto-created entities in one statement (``{entity id: ids to keep}``); no commit."""
        if not keep:
            return 0
        kept = [f"{provisional}\x1f{entity_id}" for provisional, entity_ids in keep.items() for entity_id in entity_ids]
        result = await self.session.execute(
            delete(EntityMatchTable).where(
                EntityMatchTable.dataset_id == dataset_id,
                EntityMatchTable.provisional_entity_id == any_(cast(sorted(keep), ARRAY(String))),
                EntityMatchTable.status == EntityMatchStatus.PENDING.value,
                EntityMatchTable.reviewed_by.is_(None),
                func.concat(EntityMatchTable.provisional_entity_id, "\x1f", EntityMatchTable.entity_id)
                != all_(cast(kept, ARRAY(String))),
            )
        )
        return affected_rows(result)

    async def rejected_merge_targets_for_entities(
        self, *, dataset_id: str, names: dict[str, str]
    ) -> dict[str, set[str]]:
        """`rejected_merge_targets` for many auto-created entities in one query (``{entity id: its name key}``)."""
        if not names:
            return {}
        rows = await self.session.execute(
            select(
                EntityMatchTable.provisional_entity_id, EntityMatchTable.normalized_value, EntityMatchTable.entity_id
            ).where(
                EntityMatchTable.dataset_id == dataset_id,
                EntityMatchTable.status == EntityMatchStatus.REJECTED.value,
                EntityMatchTable.decision_source.is_distinct_from(DecisionSource.RECONCILE.value),
                or_(
                    EntityMatchTable.normalized_value == any_(cast(sorted(set(names.values())), ARRAY(String))),
                    EntityMatchTable.provisional_entity_id == any_(cast(sorted(names), ARRAY(String))),
                ),
            )
        )
        by_name: dict[str, set[str]] = defaultdict(set)
        by_entity: dict[str, set[str]] = defaultdict(set)
        for provisional, name, entity_id in rows.all():
            if name is not None:
                by_name[name].add(entity_id)
            if provisional is not None:
                by_entity[provisional].add(entity_id)
        return {
            row_id: found
            for row_id, key in names.items()
            if (found := by_name.get(key, set()) | by_entity.get(row_id, set()))
        }

    async def rejected_merge_targets(
        self, *, dataset_id: str, normalized_name: str, provisional_entity_id: str | None = None
    ) -> set[str]:
        """Entity ids an analyst already declined for this name (and this auto-created entity, when given).

        Either as a merge, or as a name-group match for the same name (an unmerged name group). A
        suggestion the sweep closed because the name resolved elsewhere (`reconcile`) is not a decision
        and blocks nothing.
        """
        declined = [EntityMatchTable.normalized_value == normalized_name]
        if provisional_entity_id is not None:
            declined.append(EntityMatchTable.provisional_entity_id == provisional_entity_id)
        rows = (
            await self.session.execute(
                select(EntityMatchTable.entity_id).where(
                    EntityMatchTable.dataset_id == dataset_id,
                    EntityMatchTable.status == EntityMatchStatus.REJECTED.value,
                    EntityMatchTable.decision_source.is_distinct_from(DecisionSource.RECONCILE.value),
                    or_(*declined),
                )
            )
        ).scalars()
        return set(rows)

    async def rejected_merge_targets_many(self, *, dataset_id: str, normalized_names: list[str]) -> dict[str, set[str]]:
        """`rejected_merge_targets` (without an auto-created entity) for many names in one query: name -> entity ids."""
        if not normalized_names:
            return {}
        rows = await self.session.execute(
            select(EntityMatchTable.normalized_value, EntityMatchTable.entity_id).where(
                EntityMatchTable.dataset_id == dataset_id,
                EntityMatchTable.status == EntityMatchStatus.REJECTED.value,
                EntityMatchTable.decision_source.is_distinct_from(DecisionSource.RECONCILE.value),
                EntityMatchTable.normalized_value == any_(cast(normalized_names, ARRAY(String))),
            )
        )
        out: dict[str, set[str]] = defaultdict(set)
        for name, entity_id in rows.all():
            out[name].add(entity_id)
        return out

    async def merge_rule_counts(self, *, dataset_id: str) -> list[MergeRuleCount]:
        """Per automatic-merge rule: name groups still merged by it, and those a person unmerged since."""
        rule = EntityMatchTable.explanation["auto_rule"].astext
        made_by_rule = and_(
            EntityMatchTable.status == EntityMatchStatus.CONFIRMED.value,
            EntityMatchTable.decision_source == DecisionSource.SYSTEM_AUTO.value,
        )
        undone = and_(
            EntityMatchTable.status == EntityMatchStatus.REJECTED.value,
            EntityMatchTable.decision_source == DecisionSource.ANALYST.value,
        )
        rows = await self.session.execute(
            select(
                rule.label("rule"),
                func.count().filter(made_by_rule).label("merged"),
                func.count().filter(undone).label("unmerged"),
            )
            .where(EntityMatchTable.dataset_id == dataset_id, rule.is_not(None), EntityMatchTable.mention_id.is_(None))
            .group_by(rule)
            .order_by(desc("merged"))
        )
        return [MergeRuleCount.model_validate(dict(r._mapping)) for r in rows if r.merged or r.unmerged]

    async def prune_merge_pending(
        self, *, dataset_id: str, provisional_entity_id: str, keep_entity_ids: set[str]
    ) -> int:
        """Drop stale `pending` merge rows a re-run no longer proposes (see `prune_name_group_pending`)."""
        conds = [
            EntityMatchTable.dataset_id == dataset_id,
            EntityMatchTable.provisional_entity_id == provisional_entity_id,
            EntityMatchTable.status == EntityMatchStatus.PENDING.value,
            EntityMatchTable.reviewed_by.is_(None),
        ]
        if keep_entity_ids:
            conds.append(EntityMatchTable.entity_id.notin_(keep_entity_ids))
        result = await self.session.execute(delete(EntityMatchTable).where(*conds))
        await self.session.commit()
        return affected_rows(result)

    async def list_for_provisional(self, *, provisional_entity_id: str) -> list[EntityMatch]:
        """Merge proposals for one provisional entity (the entity-page panel), best first."""
        canon = EntityTable.__table__.alias("canon")
        rows = (
            await self.session.execute(
                select(EntityMatchTable, canon.c.display_name, canon.c.entity_type, canon.c.person_id)
                .join(canon, canon.c.id == EntityMatchTable.entity_id)
                .where(EntityMatchTable.provisional_entity_id == provisional_entity_id)
                .order_by(desc(EntityMatchTable.similarity_score), EntityMatchTable.id)
            )
        ).all()
        out = []
        for row, dname, etype, pid in rows:
            m = EntityMatch.model_validate(row).model_copy(
                update={
                    "entity_name": dname,
                    "entity_type": str(etype) if etype is not None else None,
                    "entity_person_id": str(pid) if pid is not None else None,
                }
            )
            out.append(m)
        return out

    async def list_duplicates_of(self, *, entity_id: str) -> list[EntityMatch]:
        """Pending proposals that something else is this entity, best first.

        Auto-created entities that may duplicate it (`provisional_name` set) and unresolved name groups that
        may be it (`normalized_value` set).
        """
        stub = EntityTable.__table__.alias("stub")
        rows = (
            await self.session.execute(
                select(EntityMatchTable, stub.c.display_name)
                .outerjoin(stub, stub.c.id == EntityMatchTable.provisional_entity_id)
                .where(
                    EntityMatchTable.entity_id == entity_id,
                    EntityMatchTable.status == EntityMatchStatus.PENDING.value,
                    EntityMatchTable.mention_id.is_(None),
                    or_(
                        EntityMatchTable.provisional_entity_id.is_not(None),
                        EntityMatchTable.normalized_value.is_not(None),
                    ),
                )
                .order_by(desc(EntityMatchTable.similarity_score), EntityMatchTable.id)
            )
        ).all()
        return [EntityMatch.model_validate(row).model_copy(update={"provisional_name": name}) for row, name in rows]

    async def list_for_name_group(self, *, dataset_id: str, normalized_value: str) -> list[EntityMatch]:
        """Every group-level candidate row for one name group, best score first."""
        rows = await self.session.execute(
            select(EntityMatchTable)
            .where(
                EntityMatchTable.dataset_id == dataset_id,
                EntityMatchTable.normalized_value == normalized_value,
                EntityMatchTable.mention_id.is_(None),
            )
            .order_by(desc(EntityMatchTable.similarity_score), EntityMatchTable.id)
        )
        return [EntityMatch.model_validate(r) for r in rows.scalars().all()]

    async def _candidates_for_names(self, conditions: list, names: list[str]) -> dict[str, list[EntityMatch]]:
        """Group-level candidates per name (best first), with the candidate entity's name/type/provisional flag."""
        cand_rows = (
            await self.session.execute(
                select(
                    EntityMatchTable,
                    EntityTable.display_name,
                    EntityTable.entity_type,
                    EntityTable.person_id,
                    is_canonical_entity().label("canonical"),
                )
                .join(EntityTable, EntityTable.id == EntityMatchTable.entity_id)
                .where(*conditions, EntityMatchTable.normalized_value.in_(names))
                .order_by(desc(EntityMatchTable.similarity_score), EntityMatchTable.id)
            )
        ).all()
        pending_merges = await self._pending_merge_counts(
            {row.entity_id for row, *_, canonical in cand_rows if not canonical}
        )
        by_name: dict[str, list[EntityMatch]] = defaultdict(list)
        for row, display_name, etype, person_id, canonical in cand_rows:
            if row.normalized_value is not None:
                by_name[row.normalized_value].append(
                    EntityMatch.model_validate(row).model_copy(
                        update={
                            "entity_name": display_name,
                            "entity_type": str(etype) if etype is not None else None,
                            "entity_person_id": str(person_id) if person_id is not None else None,
                            "entity_is_provisional": not canonical,
                            "entity_pending_merge_count": None if canonical else pending_merges.get(row.entity_id, 0),
                        }
                    )
                )
        return by_name

    async def pending_resolutions(self, *, dataset_id: str, names: list[str]) -> dict[str, list[EntityMatch]]:
        """Pending resolutions (name group -> entity) for these names, best first -- for the Resolve queue."""
        if not names:
            return {}
        return await self._candidates_for_names(
            [
                EntityMatchTable.dataset_id == dataset_id,
                EntityMatchTable.mention_id.is_(None),
                EntityMatchTable.status == EntityMatchStatus.PENDING,
            ],
            names,
        )

    async def list_match_groups(self, request: EntityMatchSearchParameters) -> PaginatedEntityMatchGroupsResponse:
        """Grouped review queue: one card per name group, best candidate + alternatives nested.

        The shape a fast bulk-annotation UI wants -- not N flat rows to group client-side.
        """
        base = [EntityMatchTable.mention_id.is_(None), EntityMatchTable.normalized_value.is_not(None)]
        if request.dataset_ids:
            base.append(EntityMatchTable.dataset_id.in_(request.dataset_ids))
        if request.status:
            base.append(EntityMatchTable.status == request.status)
        if request.min_similarity is not None:
            base.append(EntityMatchTable.similarity_score >= request.min_similarity)
        unfiltered = list(base)  # before hiding provisional targets -- to report how many are hidden
        if not request.include_provisional_entities:
            base.append(EntityMatchTable.entity_id.in_(select(EntityTable.id).where(is_canonical_entity())))

        def _group_where(conditions: list) -> list:
            if not request.entity_id:
                return list(conditions)
            return [
                *conditions,
                EntityMatchTable.normalized_value.in_(
                    select(EntityMatchTable.normalized_value).where(
                        *conditions, EntityMatchTable.entity_id == request.entity_id
                    )
                ),
            ]

        group_where = _group_where(base)

        name_q = (
            select(
                EntityMatchTable.dataset_id,
                EntityMatchTable.normalized_value,
                func.max(EntityMatchTable.similarity_score).label("best"),
                func.coalesce(func.max(EntityMatchTable.mention_count), 0).label("mc"),
                func.min(EntityMatchTable.status).label("st"),
            )
            .where(*group_where)
            .group_by(EntityMatchTable.dataset_id, EntityMatchTable.normalized_value)
        )
        total = (await self.session.execute(select(func.count()).select_from(name_q.subquery()))).scalar_one()
        hidden_provisional = 0
        if not request.include_provisional_entities:
            everything = (
                select(EntityMatchTable.normalized_value)
                .where(*_group_where(unfiltered))
                .group_by(EntityMatchTable.dataset_id, EntityMatchTable.normalized_value)
            )
            hidden_provisional = (
                await self.session.execute(select(func.count()).select_from(everything.subquery()))
            ).scalar_one() - total

        order = desc("mc") if request.sort_by == EntityMatchSortField.DATE_CREATED else desc("best")
        page_rows = (
            await self.session.execute(
                name_q.order_by(order, EntityMatchTable.dataset_id, EntityMatchTable.normalized_value.collate("C"))
                .offset((request.page - 1) * request.limit)
                .limit(request.limit)
            )
        ).all()
        names = [r.normalized_value for r in page_rows]
        if not names:
            return PaginatedEntityMatchGroupsResponse(
                total=total,
                page=request.page,
                limit=request.limit,
                data=[],
                hidden_provisional_total=hidden_provisional,
            )

        by_name = await self._candidates_for_names(base, names)

        # one query for a representative surface form + file count per name
        surf_rows = (
            await self.session.execute(
                select(
                    MentionTable.normalized_value,
                    func.mode().within_group(MentionTable.surface_text).label("surface"),
                    func.count(func.distinct(func.coalesce(MentionTable.file_id, MentionTable.mentioned_id))).label(
                        "files"
                    ),
                )
                .where(
                    MentionTable.entity_attribute == "name",
                    MentionTable.normalized_value.in_(names),
                )
                .group_by(MentionTable.normalized_value)
            )
        ).all()
        surface = {r.normalized_value: (r.surface, r.files) for r in surf_rows}

        data = []
        for r in page_rows:
            cands = by_name.get(r.normalized_value, [])
            if not cands:
                continue
            surf, files = surface.get(r.normalized_value, (r.normalized_value, 0))
            data.append(
                EntityMatchGroup(
                    dataset_id=r.dataset_id,
                    normalized_value=r.normalized_value,
                    surface=surf or r.normalized_value,
                    mention_count=cands[0].mention_count or int(r.mc),
                    file_count=files or 0,
                    status=r.st,
                    top=cands[0],
                    alternatives=cands[1:],
                )
            )
        return PaginatedEntityMatchGroupsResponse(
            total=total, page=request.page, limit=request.limit, data=data, hidden_provisional_total=hidden_provisional
        )

    async def _pending_merge_counts(self, provisional_ids: set[str]) -> dict[str, int]:
        """`provisional entity id -> pending merge proposals` filed against it."""
        if not provisional_ids:
            return {}
        rows = await self.session.execute(
            select(EntityMatchTable.provisional_entity_id, func.count())
            .where(
                EntityMatchTable.provisional_entity_id.in_(provisional_ids),
                EntityMatchTable.status == EntityMatchStatus.PENDING,
            )
            .group_by(EntityMatchTable.provisional_entity_id)
        )
        return {pid: n for pid, n in rows.all()}

    async def get_match_by_id(self, match_id: str) -> EntityMatch | None:
        """Retrieve a candidate resolution by ID."""
        result = await self.session.execute(select(EntityMatchTable).where(EntityMatchTable.id == match_id))
        row = result.scalar_one_or_none()
        return EntityMatch.model_validate(row) if row else None

    async def list_matches(self, request: EntityMatchSearchParameters) -> PaginatedEntityMatchesResponse:
        """Query the resolution review queue."""
        where = []
        if request.entity_id:
            where.append(EntityMatchTable.entity_id == request.entity_id)
        if request.mention_id:
            where.append(EntityMatchTable.mention_id == request.mention_id)
        if request.dataset_ids:
            where.append(EntityMatchTable.dataset_id.in_(request.dataset_ids))
        if request.status:
            where.append(EntityMatchTable.status == request.status)
        if request.min_similarity is not None:
            where.append(EntityMatchTable.similarity_score >= request.min_similarity)

        count_result = await self.session.execute(select(func.count(EntityMatchTable.id)).where(*where))
        total = count_result.scalar_one()

        sort_column = {
            EntityMatchSortField.DATE_CREATED: EntityMatchTable.date_created,
            EntityMatchSortField.SIMILARITY_SCORE: EntityMatchTable.similarity_score,
        }[request.sort_by]
        order = desc(sort_column) if request.sort_order == SortOrder.DESC else asc(sort_column)

        stmt = (
            select(EntityMatchTable)
            .where(*where)
            .order_by(order, EntityMatchTable.id)
            .offset((request.page - 1) * request.limit)
            .limit(request.limit)
        )
        result = await self.session.execute(stmt)
        data = [EntityMatch.model_validate(m) for m in result.scalars().all()]
        return PaginatedEntityMatchesResponse(total=total, page=request.page, limit=request.limit, data=data)

    async def _apply_decision(
        self, match_id: str, *, status: EntityMatchStatus, reviewed_by: str | None, review_note: str | None
    ) -> EntityMatchTable | None:
        """Apply one confirm/reject (no commit). Confirming also attaches + rejects siblings."""
        now = datetime.now(UTC)
        row = (
            await self.session.execute(
                update(EntityMatchTable)
                .where(EntityMatchTable.id == match_id)
                .values(
                    status=status,
                    reviewed_by=reviewed_by,
                    reviewed_at=now,
                    review_note=review_note,
                    decision_source=DecisionSource.ANALYST.value,
                )
                .returning(EntityMatchTable)
            )
        ).scalar_one_or_none()
        if row is None:
            return None

        if status != EntityMatchStatus.CONFIRMED:
            return row

        sibling_stamp = {
            "status": EntityMatchStatus.REJECTED.value,
            "reviewed_by": reviewed_by,
            "reviewed_at": now,
            "decision_source": DecisionSource.SIBLING_AUTO.value,
        }
        if row.mention_id:
            await self.session.execute(
                update(MentionTable).where(MentionTable.id == row.mention_id).values(entity_id=row.entity_id)
            )
            await self.session.execute(
                update(EntityMatchTable)
                .where(
                    EntityMatchTable.mention_id == row.mention_id,
                    EntityMatchTable.id != match_id,
                    EntityMatchTable.status == EntityMatchStatus.PENDING,
                )
                .values(**sibling_stamp)
            )
        elif row.normalized_value:
            # the name is this entity, so each mention is its type too, however the recognizer tagged it
            entity_type = await self.session.scalar(
                select(EntityTable.entity_type).where(EntityTable.id == row.entity_id)
            )
            await self.session.execute(
                update(MentionTable)
                .where(
                    MentionTable.dataset_ids.contains([row.dataset_id]),
                    MentionTable.entity_id.is_(None),
                    MentionTable.entity_attribute == "name",
                    MentionTable.normalized_value == row.normalized_value,
                )
                .values(entity_id=row.entity_id, **({"entity_type": entity_type} if entity_type in _NAME_TYPES else {}))
            )
            await self.session.execute(
                update(EntityMatchTable)
                .where(
                    EntityMatchTable.dataset_id == row.dataset_id,
                    EntityMatchTable.normalized_value == row.normalized_value,
                    EntityMatchTable.mention_id.is_(None),
                    EntityMatchTable.id != match_id,
                    EntityMatchTable.status == EntityMatchStatus.PENDING,
                )
                .values(**sibling_stamp)
            )
        if row.provisional_entity_id and row.provisional_entity_id != row.entity_id:
            # other merge proposals for this stub are moot once it's gone
            await self.session.execute(
                delete(EntityMatchTable).where(
                    EntityMatchTable.provisional_entity_id == row.provisional_entity_id,
                    EntityMatchTable.id != match_id,
                )
            )
            await self._merge(canonical_id=row.entity_id, provisional_id=row.provisional_entity_id)
        return row

    async def reopen_match(self, match_id: str) -> EntityMatch | None:
        """Undo a confirmation: back to pending, its mentions unresolved, auto-rejected siblings reopened.

        For a wrong auto-confirmation found after the fact -- it returns to the Resolve
        queue for an analyst to decide, instead of being silently flipped.
        """
        row = (
            await self.session.execute(
                update(EntityMatchTable)
                .where(EntityMatchTable.id == match_id, EntityMatchTable.status == EntityMatchStatus.CONFIRMED)
                .values(status=EntityMatchStatus.PENDING, reviewed_by=None, reviewed_at=None, decision_source=None)
                .returning(EntityMatchTable)
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        if row.mention_id:
            mentions = MentionTable.id == row.mention_id
            siblings = EntityMatchTable.mention_id == row.mention_id
        else:
            mentions = and_(
                MentionTable.dataset_ids.contains([row.dataset_id]),
                MentionTable.entity_attribute == "name",
                MentionTable.normalized_value == row.normalized_value,
            )
            siblings = and_(
                EntityMatchTable.dataset_id == row.dataset_id,
                EntityMatchTable.normalized_value == row.normalized_value,
                EntityMatchTable.mention_id.is_(None),
            )
        await self.session.execute(
            update(MentionTable).where(mentions, MentionTable.entity_id == row.entity_id).values(entity_id=None)
        )
        await self.session.execute(
            update(EntityMatchTable)
            .where(
                siblings,
                EntityMatchTable.id != match_id,
                EntityMatchTable.decision_source == DecisionSource.SIBLING_AUTO.value,
            )
            .values(status=EntityMatchStatus.PENDING, reviewed_by=None, reviewed_at=None, decision_source=None)
        )
        await drop_emptied_entities(self.session, [row.entity_id])
        await self.session.commit()
        return EntityMatch.model_validate(row)

    async def unresolve_name_group(self, *, entity_id: str, normalized_value: str, reviewed_by: str) -> int:
        """Send a name group resolved to an entity back to the Resolve queue. Returns mentions detached.

        Its mentions lose the entity, the group-level resolution that attached them returns to
        pending, and siblings auto-rejected by that confirmation are reopened. A resolution the
        system made by itself (an automatic merge) is rejected by `reviewed_by` instead, so the
        name is never put back on this entity. Aliases are untouched.
        """
        detached = await self.session.execute(
            update(MentionTable)
            .where(
                MentionTable.entity_id == entity_id,
                MentionTable.entity_attribute == "name",
                MentionTable.normalized_value == normalized_value,
            )
            .values(entity_id=None)
        )
        group = and_(EntityMatchTable.normalized_value == normalized_value, EntityMatchTable.mention_id.is_(None))
        reopen = {
            "status": EntityMatchStatus.PENDING,
            "reviewed_by": None,
            "reviewed_at": None,
            "decision_source": None,
        }
        confirmed = and_(
            group, EntityMatchTable.entity_id == entity_id, EntityMatchTable.status == EntityMatchStatus.CONFIRMED
        )
        await self.session.execute(
            update(EntityMatchTable)
            .where(confirmed, EntityMatchTable.decision_source == DecisionSource.SYSTEM_AUTO.value)
            .values(
                status=EntityMatchStatus.REJECTED,
                reviewed_by=reviewed_by,
                reviewed_at=datetime.now(UTC),
                decision_source=DecisionSource.ANALYST.value,
            )
        )
        await self.session.execute(update(EntityMatchTable).where(confirmed).values(**reopen))
        await self.session.execute(
            update(EntityMatchTable)
            .where(group, EntityMatchTable.decision_source == DecisionSource.SIBLING_AUTO.value)
            .values(**reopen)
        )
        await drop_emptied_entities(self.session, [entity_id])
        await self.session.commit()
        return affected_rows(detached)

    async def resolve_match(self, match_id: str, review: EntityMatchReview) -> EntityMatch | None:
        """Confirm or reject one candidate. On confirm: attach + merge provisional + reject siblings."""
        row = await self._apply_decision(
            match_id, status=review.status, reviewed_by=review.reviewed_by, review_note=review.review_note
        )
        await self.session.commit()
        if row is not None and review.status == EntityMatchStatus.CONFIRMED:
            await _offer_settled_links([row.entity_id], session=self.session)
        return EntityMatch.model_validate(row) if row is not None else None

    async def resolve_matches_batch(self, *, reviewed_by: str, decisions: list[EntityMatchBatchItem]) -> dict[str, int]:
        """Apply many confirm/reject decisions in one transaction (fast bulk annotation)."""
        counts = {"confirmed": 0, "rejected": 0, "not_found": 0}
        settled: set[str] = set()
        for item in decisions:
            row = await self._apply_decision(
                item.match_id, status=item.status, reviewed_by=reviewed_by, review_note=item.review_note
            )
            if row is None:
                counts["not_found"] += 1
            else:
                counts["confirmed" if item.status == EntityMatchStatus.CONFIRMED else "rejected"] += 1
                if item.status == EntityMatchStatus.CONFIRMED:
                    settled.add(row.entity_id)
        await self.session.commit()
        await _offer_settled_links(sorted(settled), session=self.session)
        return counts

    async def dismiss_name_group(
        self, *, dataset_id: str, normalized_value: str, reviewed_by: str, review_note: str | None = None
    ) -> int:
        """'None of these' -- reject every pending group-level row for a name. Returns rows rejected."""
        result = await self.session.execute(
            update(EntityMatchTable)
            .where(
                EntityMatchTable.dataset_id == dataset_id,
                EntityMatchTable.normalized_value == normalized_value,
                EntityMatchTable.mention_id.is_(None),
                EntityMatchTable.status == EntityMatchStatus.PENDING,
            )
            .values(
                status=EntityMatchStatus.REJECTED.value,
                reviewed_by=reviewed_by,
                reviewed_at=datetime.now(UTC),
                review_note=review_note,
                decision_source=DecisionSource.ANALYST.value,
            )
        )
        await self.session.commit()
        return affected_rows(result)

    async def _merge(self, *, canonical_id: str, provisional_id: str) -> None:
        """Fold a provisional entity into the canonical one, keeping its name as an alias."""
        await fold_entity(self.session, source_id=provisional_id, target_id=canonical_id)

    async def delete_by_dataset_id(self, dataset_id: str) -> int:
        """Delete all candidate resolutions for a dataset (used by reset-entities)."""
        result = await self.session.execute(delete(EntityMatchTable).where(EntityMatchTable.dataset_id == dataset_id))
        await self.session.commit()
        return affected_rows(result)


async def _offer_settled_links(entity_ids: list[str], *, session: AsyncSession) -> None:
    """A name an analyst just settled may finish an email-signature link: offer it as a suggestion now."""
    if entity_ids:
        await PostgresMentionRelationshipRepository(session=session).promote_to_candidates(entity_ids=entity_ids)
