from datetime import UTC, datetime

from sqlalchemy import asc, delete, desc, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.relationship_candidate import RelationshipCandidateRepository
from cipher.datastores.postgres.repositories.entity import PostgresEntityRepository
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.entity_relationship_candidate import (
    EntityRelationshipCandidateTable,
)
from cipher.datastores.postgres.utils import affected_rows, engine_of, row_batches
from cipher.schemas.graph.entity_relationship import (
    EntityRelationshipCreate,
    PaginatedRelationshipCandidatesResponse,
    RelationshipCandidate,
    RelationshipCandidateCreate,
    RelationshipCandidateSearchParameters,
    RelationshipCandidateStatus,
    RelationshipReview,
)
from cipher.schemas.graph.ontology import RelationshipSource, RelationshipType


class PostgresRelationshipCandidateRepository(RelationshipCandidateRepository):
    """Postgres datastore for proposed edges awaiting review."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_table(self):
        """Create the entity_relationship_candidate table using SQLAlchemy metadata."""
        async with engine_of(self.session).begin() as conn:
            await conn.run_sync(EntityRelationshipCandidateTable.metadata.create_all)

    async def create_batch(self, candidates: list[RelationshipCandidateCreate]) -> int:
        """Bulk-propose candidate edges, ignoring any already proposed."""
        if not candidates:
            return 0
        for batch in row_batches(EntityRelationshipCandidateTable, [c.model_dump(by_alias=False) for c in candidates]):
            await self.session.execute(
                pg_insert(EntityRelationshipCandidateTable)
                .values(batch)
                .on_conflict_do_nothing(constraint="uq_entity_relationship_candidate_triple")
            )
        await self.session.commit()
        return len(candidates)

    async def get_by_id(self, candidate_id: str) -> RelationshipCandidate | None:
        """Retrieve a candidate edge by ID."""
        result = await self.session.execute(
            select(EntityRelationshipCandidateTable).where(EntityRelationshipCandidateTable.id == candidate_id)
        )
        row = result.scalar_one_or_none()
        return RelationshipCandidate.model_validate(row) if row else None

    async def list_candidates(
        self, request: RelationshipCandidateSearchParameters
    ) -> PaginatedRelationshipCandidatesResponse:
        """Query the relationship review queue."""
        where = []
        if request.src_entity_id:
            where.append(EntityRelationshipCandidateTable.src_entity_id == request.src_entity_id)
        if request.dst_entity_id:
            where.append(EntityRelationshipCandidateTable.dst_entity_id == request.dst_entity_id)
        if request.entity_id:
            where.append(
                or_(
                    EntityRelationshipCandidateTable.src_entity_id == request.entity_id,
                    EntityRelationshipCandidateTable.dst_entity_id == request.entity_id,
                )
            )
        if request.dataset_id:
            where.append(EntityRelationshipCandidateTable.dataset_id == request.dataset_id)
        if request.status:
            where.append(EntityRelationshipCandidateTable.status == request.status)

        count_result = await self.session.execute(select(func.count(EntityRelationshipCandidateTable.id)).where(*where))
        total = count_result.scalar_one()

        order = (
            desc(EntityRelationshipCandidateTable.confidence)
            if request.sort_order.value == "desc"
            else asc(EntityRelationshipCandidateTable.confidence)
        )
        stmt = (
            select(EntityRelationshipCandidateTable)
            .where(*where)
            .order_by(order, EntityRelationshipCandidateTable.id)
            .offset((request.page - 1) * request.limit)
            .limit(request.limit)
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        ids = {r.src_entity_id for r in rows} | {r.dst_entity_id for r in rows}
        names = dict(
            (
                await self.session.execute(
                    select(EntityTable.id, EntityTable.display_name).where(EntityTable.id.in_(ids))
                )
            )
            .tuples()
            .all()
        )
        data = [
            RelationshipCandidate.model_validate(r).model_copy(
                update={"src_name": names.get(r.src_entity_id), "dst_name": names.get(r.dst_entity_id)}
            )
            for r in rows
        ]
        return PaginatedRelationshipCandidatesResponse(total=total, page=request.page, limit=request.limit, data=data)

    async def resolve(self, candidate_id: str, review: RelationshipReview) -> RelationshipCandidate | None:
        """Record a decision; on confirm, promote the candidate into `entity_relationship`."""
        stmt = (
            update(EntityRelationshipCandidateTable)
            .where(EntityRelationshipCandidateTable.id == candidate_id)
            .values(
                status=review.status,
                reviewed_by=review.reviewed_by,
                reviewed_at=datetime.now(UTC),
                review_note=review.review_note,
            )
            .returning(EntityRelationshipCandidateTable)
        )
        result = await self.session.execute(stmt)
        row = result.scalar_one_or_none()
        if not row:
            await self.session.commit()
            return None

        # read before anything below commits (the parent setter does), which would expire `row`
        candidate = RelationshipCandidate.model_validate(row)
        if (
            review.status == RelationshipCandidateStatus.CONFIRMED
            and row.relationship_type == RelationshipType.SUB_ORG_OF
        ):
            # an organization has one parent: route through the detail row that owns it (cycle-checked)

            await PostgresEntityRepository(session=self.session).set_organization_parent(
                row.src_entity_id, row.dst_entity_id, reviewed_by=review.reviewed_by
            )
        elif review.status == RelationshipCandidateStatus.CONFIRMED:
            edge = EntityRelationshipCreate(
                dataset_ids=[row.dataset_id],
                src_entity_id=row.src_entity_id,
                dst_entity_id=row.dst_entity_id,
                relationship_type=row.relationship_type,
                source=RelationshipSource.EXTRACTION,
                weight=row.confidence,
                attributes=row.attributes or {},
                date_observed_start=(row.explanation or {}).get("date_first"),
                date_observed_end=(row.explanation or {}).get("date_last"),
            )
            insert_stmt = pg_insert(EntityRelationshipTable).values(
                **edge.model_dump(by_alias=False), reviewed_by=review.reviewed_by, date_reviewed=datetime.now(UTC)
            )
            await self.session.execute(
                insert_stmt.on_conflict_do_update(
                    constraint="uq_entity_relationship_triple",
                    set_={
                        "weight": insert_stmt.excluded.weight,
                        "source": insert_stmt.excluded.source,
                        "attributes": EntityRelationshipTable.attributes.op("||")(insert_stmt.excluded.attributes),
                        "reviewed_by": insert_stmt.excluded.reviewed_by,
                        "date_reviewed": insert_stmt.excluded.date_reviewed,
                    },
                )
            )

        await self.session.commit()
        return candidate

    async def delete_by_dataset_id(self, dataset_id: str) -> int:
        """Delete all candidate edges for a dataset (used by reset-entities)."""
        result = await self.session.execute(
            delete(EntityRelationshipCandidateTable).where(EntityRelationshipCandidateTable.dataset_id == dataset_id)
        )
        await self.session.commit()
        return affected_rows(result)
