from sqlalchemy import asc, delete, desc, exists, func, literal, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.person import PersonRepository
from cipher.datastores.postgres.repositories._merge import repoint_entity_references
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.face import FaceTable
from cipher.datastores.postgres.tables.face_match import FaceMatchTable
from cipher.datastores.postgres.tables.person import PersonTable
from cipher.datastores.postgres.utils import contains_pattern
from cipher.datastores.postgres.vectors import nearest
from cipher.datastores.vector_search import vector_search
from cipher.schemas._base.common import SortOrder
from cipher.schemas.identity.face import FACE_EMBEDDING_DIMENSION
from cipher.schemas.identity.face_match import FaceMatchStatus
from cipher.schemas.identity.person import (
    PaginatedPersonsResponse,
    Person,
    PersonCreate,
    PersonMergeResult,
    PersonMergeSuggestion,
    PersonSearchParameters,
    PersonSortField,
    PersonSource,
    PersonUpdate,
)
from cipher.schemas.interaction.tag import TagSource, TagTargetType


class PostgresPersonRepository(PersonRepository):
    """Postgres datastore implementation for persons using SQLAlchemy."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_table(self):
        """Create the person table using SQLAlchemy metadata."""
        async with self.session.bind.begin() as conn:
            await conn.run_sync(PersonTable.metadata.create_all)

    async def get_count(self) -> int:
        """Get total count of persons."""
        result = await self.session.execute(select(func.count(PersonTable.id)))
        return result.scalar_one()

    async def add_person(self, person: PersonCreate, *, source: TagSource | None = None) -> Person:
        """Create a new person; its `tags` are recorded as `source`'s on the person's entity (same id).

        `person.tags` mirrors the entity's tags once `upsert_person_entity` creates the bridge.
        """
        person_table = PersonTable(**person.model_dump(exclude={"tags"}))
        self.session.add(person_table)
        await self.session.commit()
        await self.session.refresh(person_table)
        created = Person.model_validate(person_table)
        if person.tags:
            if source is None:
                raise ValueError("Person tags need a source (who or what tagged them)")
            await PostgresTagRepository(self.session).set_tags(
                target_type=TagTargetType.ENTITY, target_id=created.id, tags=person.tags, source=source
            )
        return created

    async def get_person_by_id(self, person_id: str) -> Person | None:
        """Retrieve a person by ID."""
        result = await self.session.execute(select(PersonTable).where(PersonTable.id == person_id))
        person_table = result.scalar_one_or_none()
        return Person.model_validate(person_table) if person_table else None

    async def update_person(self, person_id: str, data: PersonUpdate, *, user_id: str) -> Person | None:
        """Update a person by ID; a `tags` list is recorded as `user_id`'s edit on the person's entity."""
        if data.tags is not None:
            await PostgresTagRepository(self.session).set_tags(
                target_type=TagTargetType.ENTITY, target_id=person_id, tags=data.tags, source=TagSource.user(user_id)
            )
        update_dict = data.model_dump(exclude_unset=True, exclude={"tags"}, by_alias=False)
        stmt = update(PersonTable).where(PersonTable.id == person_id).values(**update_dict).returning(PersonTable)
        result = await self.session.execute(stmt)
        person_table = result.scalar_one_or_none()
        # Validate to the Pydantic model before commit() expires
        # person_table's attributes -- reading them afterward would trigger
        # a lazy load, which fails outside an awaited context (MissingGreenlet).
        person = Person.model_validate(person_table) if person_table else None
        await self.session.commit()
        return person

    async def delete_person(self, person_id: str) -> bool:
        """Delete a person by ID.

        Assigned faces are kept, just unlinked. Reviewed `face_match` decisions
        (confirmed / rejected) are kept too -- the person's id still groups the
        faces they were made about; only its pending matches go.
        """
        await self._release_faces([person_id])
        result = await self.session.execute(delete(PersonTable).where(PersonTable.id == person_id))
        await self.session.commit()
        return bool(result.rowcount)

    async def _release_faces(self, person_ids: list[str]) -> int:
        """Unlink the faces of persons about to be deleted and drop their pending matches. Returns faces unlinked."""
        faces = await self.session.execute(
            update(FaceTable)
            .where(FaceTable.person_id.in_(person_ids))
            .values(
                person_id=None,
                assignment_method=None,
                assignment_confidence=None,
                is_representative=False,
                is_primary=False,
            )
        )
        await self.session.execute(
            delete(FaceMatchTable).where(
                FaceMatchTable.person_id.in_(person_ids), FaceMatchTable.status == FaceMatchStatus.PENDING
            )
        )
        return faces.rowcount or 0

    async def merge_persons(self, *, target_id: str, source_id: str) -> PersonMergeResult:
        """Fold ``source_id`` into ``target_id`` and delete the source, atomically.

        Everything that points at the source person -- by its own id or by its
        shared-id `entity` bridge node -- is repointed onto the target:
        assigned `face` rows, pending `face_match` rows, `event_participant`
        links, `comment` threads (person and entity), name `mention` rows,
        `entity_relationship` edges (selectors, family, communication,
        co-occurrence...), and the `entity_relationship_candidate` /
        `entity_match` review queues. Colliding rows and self-referential
        edges are dropped rather than repointed. Moved faces lose their
        representative / primary flags (that curation was specific to the
        source record, and keeping it risks blowing the per-person cap or
        leaving two primaries). Scalar fields are unioned: the target keeps
        its own name / DOB / sex, only borrowing the source's where its own is
        empty, and the source's name and aliases are folded into the target's
        alias list.

        Both persons must exist and differ; raises ``ValueError`` otherwise.
        """
        if target_id == source_id:
            raise ValueError("cannot merge a person into itself")

        rows = await self.session.execute(select(PersonTable).where(PersonTable.id.in_([target_id, source_id])))
        by_id = {row.id: row for row in rows.scalars().all()}
        target, source = by_id.get(target_id), by_id.get(source_id)
        if target is None:
            raise ValueError(f"target person not found: {target_id}")
        if source is None:
            raise ValueError(f"source person not found: {source_id}")

        faces_moved = (
            await self.session.execute(
                update(FaceTable)
                .where(FaceTable.person_id == source_id)
                .values(person_id=target_id, is_representative=False, is_primary=False)
            )
        ).rowcount or 0

        # face_match: (face_id, person_id) is unique -- drop source rows that
        # would collide with an existing target row, then repoint the rest.
        await self.session.execute(
            delete(FaceMatchTable).where(
                FaceMatchTable.person_id == source_id,
                FaceMatchTable.face_id.in_(select(FaceMatchTable.face_id).where(FaceMatchTable.person_id == target_id)),
            )
        )
        matches_moved = (
            await self.session.execute(
                update(FaceMatchTable).where(FaceMatchTable.person_id == source_id).values(person_id=target_id)
            )
        ).rowcount or 0

        # Everything keyed on the source's id / shared-id entity bridge:
        # mentions, relationship edges + candidates, entity-match review rows,
        # event participations, comment threads.
        refs = await repoint_entity_references(self.session, source_id=source_id, target_id=target_id)

        merged_aliases = list(
            dict.fromkeys([*target.aliases, *source.aliases, *([source.name] if source.name else [])])
        )
        if target.name:
            merged_aliases = [a for a in merged_aliases if a != target.name]
        merged_notes = "\n\n".join(n for n in [target.notes, source.notes] if n) or None

        await self.session.execute(
            update(PersonTable)
            .where(PersonTable.id == target_id)
            .values(
                name=target.name or source.name,
                aliases=merged_aliases,
                notes=merged_notes,
                date_of_birth=target.date_of_birth or source.date_of_birth,
                sex=target.sex or source.sex,
            )
        )

        # Drop the source's shared-id entity bridge node, then the person.
        await self.session.execute(delete(EntityTable).where(EntityTable.id == source_id))
        await self.session.execute(delete(PersonTable).where(PersonTable.id == source_id))
        await self.session.commit()

        return PersonMergeResult(
            person_id=target_id,
            faces_moved=faces_moved,
            matches_moved=matches_moved,
            event_participants_moved=refs["event_participants"],
            comments_moved=refs["comments"],
            mentions_moved=refs["mentions"],
            relationships_moved=refs["relationships"],
            relationship_candidates_moved=refs["relationship_candidates"],
            entity_matches_moved=refs["entity_matches"],
        )

    async def purge_face_clustering(self, *, only_unverified: bool = True) -> dict[str, int]:
        """Delete auto-created face-clustering persons and unlink their faces.

        The undo for `cluster-faces`: for every `source = face_clustering`
        person (by default only those an analyst has not verified), clear the
        representative/primary flags and assignment on their faces, null the
        link, then delete the person. Returns `{persons, faces}` counts.
        """
        where = [PersonTable.source == PersonSource.FACE_CLUSTERING]
        if only_unverified:
            where.append(PersonTable.is_verified.is_(False))

        person_ids = list((await self.session.execute(select(PersonTable.id).where(*where))).scalars().all())
        if not person_ids:
            return {"persons": 0, "faces": 0}

        faces_unlinked = await self._release_faces(person_ids)
        # Drop the shared-id entity bridge nodes too (entity.id == person.id).
        await self.session.execute(delete(EntityTable).where(EntityTable.id.in_(person_ids)))
        await self.session.execute(delete(PersonTable).where(PersonTable.id.in_(person_ids)))
        await self.session.commit()
        return {"persons": len(person_ids), "faces": faces_unlinked}

    async def search_persons(self, request: PersonSearchParameters) -> PaginatedPersonsResponse:
        """Query persons with filtering, pagination, and sorting."""
        where_clause = []
        if request.query:
            pattern = contains_pattern(request.query)
            tag_matches = func.jsonb_array_elements_text(PersonTable.tags).table_valued("value")
            where_clause.append(
                or_(
                    PersonTable.name.ilike(pattern),
                    exists(select(literal(1)).select_from(tag_matches).where(tag_matches.c.value.ilike(pattern))),
                )
            )
        if request.tags:
            where_clause.append(PersonTable.tags.overlap(request.tags))
        if request.is_verified is not None:
            where_clause.append(PersonTable.is_verified == request.is_verified)
        if request.source is not None:
            where_clause.append(PersonTable.source == request.source)
        if request.unnamed is True:
            where_clause.append(or_(PersonTable.name.is_(None), PersonTable.name == ""))
        elif request.unnamed is False:
            where_clause.append(PersonTable.name.is_not(None))

        count_stmt = select(func.count(PersonTable.id))
        if where_clause:
            count_stmt = count_stmt.where(*where_clause)
        count_result = await self.session.execute(count_stmt)
        total_count = count_result.scalar_one()

        is_named = func.coalesce(PersonTable.name, "") != ""
        if request.sort_by == PersonSortField.RELEVANCE:
            face_count = (
                select(func.count(FaceTable.id))
                .where(FaceTable.person_id == PersonTable.id, FaceTable.date_rejected.is_(None))
                .scalar_subquery()
            )
            order = [
                desc(PersonTable.is_verified),
                desc(is_named),
                desc(face_count),
                asc(PersonTable.name.collate("C")),
            ]
        else:
            sort_column = {
                PersonSortField.NAME: PersonTable.name.collate("C"),
                PersonSortField.DATE_CREATED: PersonTable.date_created,
                PersonSortField.DATE_UPDATED: PersonTable.date_updated,
            }[request.sort_by]
            direction = desc if request.sort_order == SortOrder.DESC else asc
            # Unnamed face clusters sort after every named person, whichever way names run.
            order = [desc(is_named), direction(sort_column).nulls_last()]

        data_stmt = select(PersonTable)
        if where_clause:
            data_stmt = data_stmt.where(*where_clause)
        data_stmt = data_stmt.order_by(*order, PersonTable.id)
        data_stmt = data_stmt.offset((request.page - 1) * request.limit).limit(request.limit)

        result = await self.session.execute(data_stmt)
        persons = [Person.model_validate(p) for p in result.scalars().all()]

        return PaginatedPersonsResponse(
            total=total_count,
            page=request.page,
            limit=request.limit,
            data=persons,
        )

    async def suggest_merge_candidates(
        self, *, person_id: str, min_similarity: float = 0.5, limit: int = 8
    ) -> list[PersonMergeSuggestion]:
        """Other persons whose representative faces resemble this person's, most similar first.

        For each of this person's representative faces, the nearest representative faces of other
        persons (quantized shortlist, re-ranked exactly; `postgres/vectors.py`); each person keeps their
        best similarity. Returns nothing if this person has no representative face with an embedding.
        """
        settings = vector_search()
        mine = (
            await self.session.execute(
                select(FaceTable.embedding).where(
                    FaceTable.person_id == person_id,
                    FaceTable.is_representative.is_(True),
                    FaceTable.embedding.is_not(None),
                )
            )
        ).scalars()
        await self.session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        others = [
            FaceTable.is_representative.is_(True),
            FaceTable.person_id.is_not(None),
            FaceTable.person_id != person_id,
        ]
        best: dict[str, float] = {}
        for embedding in mine:
            vector = [float(x) for x in embedding]
            distance = FaceTable.embedding.max_inner_product(vector)
            window = nearest(
                id_column=FaceTable.id,
                embedding=FaceTable.embedding,
                distance=distance,
                query=vector,
                dims=FACE_EMBEDDING_DIMENSION,
                where=others,
                limit=max(settings.window, limit),
                oversample=settings.face_oversample,
            )
            rows = await self.session.execute(
                select(FaceTable.person_id, -distance).where(FaceTable.id.in_(window), distance <= -min_similarity)
            )
            for other_id, similarity in rows.tuples():
                best[other_id] = max(best.get(other_id, similarity), similarity)
        ranked = sorted(best.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]
        persons = {
            row.id: row
            for row in (
                await self.session.execute(select(PersonTable).where(PersonTable.id.in_([p for p, _ in ranked])))
            ).scalars()
        }
        return [
            PersonMergeSuggestion(
                **Person.model_validate(persons[other_id]).model_dump(),
                similarity_score=max(0.0, min(1.0, float(similarity))),
            )
            for other_id, similarity in ranked
            if other_id in persons
        ]
