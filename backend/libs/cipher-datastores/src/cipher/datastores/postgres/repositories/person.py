"""Persons: an `entity` row plus its `person` row, sharing one id.

The entity holds name, aliases, notes, tags, review state and source; the person row holds date of
birth and sex, and faces point at it. docs/proposals/entity-tables.md.
"""

from uuid import uuid4

from sqlalchemy import and_, asc, delete, desc, exists, func, literal, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.person import PersonRepository
from cipher.datastores.postgres.repositories._merge import fold_entity
from cipher.datastores.postgres.repositories.entity_name_key import refresh_entity_name_keys
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.shared_rows import Removed, delete_or_detach
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.face import FaceTable
from cipher.datastores.postgres.tables.face_match import FaceMatchTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.tables.person import PersonTable
from cipher.datastores.postgres.utils import (
    affected_rows,
    contains_pattern,
    engine_of,
    normalize_name,
    required,
    strip_null_bytes,
)
from cipher.datastores.postgres.vectors import nearest
from cipher.datastores.vector_search import FACE_OVERSAMPLE, WINDOW
from cipher.schemas._base.common import SortOrder
from cipher.schemas.graph.ontology import EntitySource, EntityType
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
    PersonUpdate,
)
from cipher.schemas.interaction.tag import TagSource, TagTargetType

_ENTITY_FIELDS = ("aliases", "notes", "is_verified")
_PERSON_FIELDS = ("date_of_birth", "sex", "place_of_birth", "nationalities")


def person_from_rows(entity: EntityTable, person: PersonTable) -> Person:
    """The API's person: the entity's shared fields plus the person row's own."""
    return Person(
        id=entity.id,
        name=entity.display_name,
        aliases=list(entity.aliases or []),
        notes=entity.notes,
        tags=list(entity.tags or []),
        date_of_birth=person.date_of_birth,
        sex=person.sex,
        place_of_birth=person.place_of_birth,
        nationalities=list(person.nationalities or []),
        is_verified=entity.is_verified,
        source=entity.source,
        date_created=entity.date_created,
        date_updated=max(entity.date_updated, person.date_updated),
    )


def _people():
    return select(EntityTable, PersonTable).join(PersonTable, PersonTable.id == EntityTable.id)


class PostgresPersonRepository(PersonRepository):
    """Postgres datastore implementation for persons using SQLAlchemy."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_table(self):
        """Create the person table using SQLAlchemy metadata."""
        async with engine_of(self.session).begin() as conn:
            await conn.run_sync(PersonTable.metadata.create_all)

    async def get_count(self) -> int:
        """Get total count of persons."""
        return (await self.session.execute(select(func.count(PersonTable.id)))).scalar_one()

    async def add_person(self, person: PersonCreate, *, source: TagSource | None = None) -> Person:
        """Create a person: its entity and person rows together (same id), keyed for resolution.

        Its `tags` are recorded as `source`'s decision on the entity.
        """
        if person.tags and source is None:
            raise ValueError("Person tags need a source (who or what tagged them)")
        person_id = str(uuid4())
        display_name = person.name or None
        entity = EntityTable(
            **strip_null_bytes(
                {
                    "id": person_id,
                    "entity_type": EntityType.PERSON,
                    "display_name": display_name,
                    "display_name_normalized": normalize_name(display_name) if display_name else "",
                    "aliases": person.aliases,
                    "notes": person.notes,
                    "is_verified": person.is_verified,
                    "source": person.source,
                    "dataset_ids": [],
                }
            )
        )
        self.session.add(entity)
        await self.session.flush()
        self.session.add(
            PersonTable(
                id=person_id,
                date_of_birth=person.date_of_birth,
                sex=person.sex,
                place_of_birth=person.place_of_birth,
                nationalities=person.nationalities,
            )
        )
        await self.session.flush()
        entity.person_id = person_id
        await refresh_entity_name_keys(
            self.session,
            entity_id=person_id,
            entity_type=EntityType.PERSON,
            display_name=display_name,
            aliases=person.aliases,
        )
        await self.session.commit()
        if person.tags and source is not None:
            await PostgresTagRepository(self.session).set_tags(
                target_type=TagTargetType.ENTITY, target_id=person_id, tags=person.tags, source=source
            )
        return required(await self.get_person_by_id(person_id), entity_name="Person", identifier=person_id)

    async def get_person_by_id(self, person_id: str) -> Person | None:
        """Retrieve a person by ID."""
        row = (await self.session.execute(_people().where(EntityTable.id == person_id))).one_or_none()
        return person_from_rows(*row) if row else None

    async def update_person(self, person_id: str, data: PersonUpdate, *, user_id: str) -> Person | None:
        """Update a person by ID; a `tags` list is recorded as `user_id`'s edit on the person's entity."""
        if await self.session.get(PersonTable, person_id) is None:
            return None
        if data.tags is not None:
            await PostgresTagRepository(self.session).set_tags(
                target_type=TagTargetType.ENTITY, target_id=person_id, tags=data.tags, source=TagSource.user(user_id)
            )
        changes = data.model_dump(exclude_unset=True, exclude={"tags", "date_updated"}, by_alias=False)
        if "nationalities" in changes:
            changes["nationalities"] = list(dict.fromkeys(changes["nationalities"] or []))
        entity_values = {k: v for k, v in changes.items() if k in _ENTITY_FIELDS}
        if "name" in changes:
            display_name = changes["name"] or None
            entity_values |= {
                "display_name": display_name,
                "display_name_normalized": normalize_name(display_name) if display_name else "",
            }
        if entity_values:
            await self.session.execute(
                update(EntityTable).where(EntityTable.id == person_id).values(**strip_null_bytes(entity_values))
            )
        person_values = {k: v for k, v in changes.items() if k in _PERSON_FIELDS}
        await self.session.execute(
            update(PersonTable).where(PersonTable.id == person_id).values(**person_values, date_updated=func.now())
        )
        if "name" in changes or "aliases" in changes:
            entity = await self.session.get_one(EntityTable, person_id)
            await self.session.refresh(entity)
            await refresh_entity_name_keys(
                self.session,
                entity_id=person_id,
                entity_type=EntityType.PERSON,
                display_name=entity.display_name,
                aliases=entity.aliases or [],
            )
        await self.session.commit()
        return await self.get_person_by_id(person_id)

    async def delete_person(self, person_id: str) -> Removed:
        """Delete a person (its entity; the person row goes with it).

        Assigned faces are kept, just unlinked. Reviewed `face_match` decisions
        (confirmed / rejected) are kept too -- the person's id still groups the
        faces they were made about; only its pending matches go. A person another
        dataset also holds only leaves the caller's datasets (`delete_or_detach`).
        """
        removed = await delete_or_detach(
            self.session, EntityTable, EntityTable.id == person_id, EntityTable.entity_type == EntityType.PERSON
        )
        await self._release_faces(removed.deleted)
        await self.session.commit()
        return removed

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
        return affected_rows(faces)

    async def merge_persons(
        self, *, target_id: str, source_id: str, choices: dict[str, object] | None = None
    ) -> PersonMergeResult:
        """An analyst's merge: fold ``source_id`` into ``target_id`` (`fold_entity`) and commit.

        An analyst settled the survivor, so it is canonical, not provisional; its `source` (how it was
        first made) is kept.

        Raises:
            ValueError: same id, a missing person, or not both persons.
            MergeConflictError: date of birth or sex differ and `choices` doesn't settle them.
        """
        moved = await fold_entity(self.session, source_id=source_id, target_id=target_id, choices=choices)
        await self.session.execute(update(EntityTable).where(EntityTable.id == target_id).values(is_provisional=False))
        await self.session.commit()
        return PersonMergeResult(
            person_id=target_id,
            faces_moved=moved.get("faces", 0),
            matches_moved=moved.get("face_matches", 0),
            event_participants_moved=moved["event_participants"],
            comments_moved=moved["comments"],
            mentions_moved=moved["mentions"],
            relationships_moved=moved["relationships"],
            relationship_candidates_moved=moved["relationship_candidates"],
            entity_matches_moved=moved["entity_matches"],
        )

    async def purge_face_clustering(self, *, only_unverified: bool = True) -> dict[str, int]:
        """Delete auto-created face-clustering persons and unlink their faces.

        The undo for `cluster-faces`: for every `source = face_clustering`
        person (by default only those an analyst has not verified), clear the
        representative/primary flags and assignment on their faces, null the
        link, then delete the person. A person with mentions is always kept: an
        analyst merged a named person into it, so it holds more than clustering
        made. Returns `{persons, faces}` counts.
        """
        where = [
            EntityTable.entity_type == EntityType.PERSON,
            EntityTable.source == EntitySource.FACE_CLUSTERING,
            ~exists(select(literal(1)).where(MentionTable.entity_id == EntityTable.id)),
        ]
        if only_unverified:
            where.append(EntityTable.is_verified.is_(False))
        person_ids = list((await self.session.execute(select(EntityTable.id).where(*where))).scalars().all())
        if not person_ids:
            return {"persons": 0, "faces": 0}
        faces_unlinked = await self._release_faces(person_ids)
        await self.session.execute(delete(EntityTable).where(EntityTable.id.in_(person_ids)))
        await self.session.commit()
        return {"persons": len(person_ids), "faces": faces_unlinked}

    async def search_persons(self, request: PersonSearchParameters) -> PaginatedPersonsResponse:
        """Query persons with filtering, pagination, and sorting."""
        is_named = EntityTable.display_name.is_not(None)
        where_clause = [EntityTable.entity_type == EntityType.PERSON]
        if not request.include_provisional:
            where_clause.append(EntityTable.is_provisional.is_(False))
        if request.query:
            pattern = contains_pattern(request.query)
            tag_matches = func.jsonb_array_elements_text(EntityTable.tags).table_valued("value")
            where_clause.append(
                or_(
                    and_(
                        is_named,
                        or_(
                            EntityTable.display_name_normalized.ilike(contains_pattern(normalize_name(request.query))),
                            EntityTable.display_name.ilike(pattern),
                        ),
                    ),
                    exists(select(literal(1)).select_from(tag_matches).where(tag_matches.c.value.ilike(pattern))),
                )
            )
        if request.tags:
            where_clause.append(EntityTable.tags.overlap(request.tags))
        if request.is_verified is not None:
            where_clause.append(EntityTable.is_verified == request.is_verified)
        if request.source is not None:
            where_clause.append(EntityTable.source == request.source)
        if request.unnamed is True:
            where_clause.append(~is_named)
        elif request.unnamed is False:
            where_clause.append(is_named)

        total_count = (
            await self.session.execute(select(func.count()).select_from(EntityTable).where(*where_clause))
        ).scalar_one()

        name = EntityTable.display_name.collate("C")
        if request.sort_by == PersonSortField.RELEVANCE:
            face_count = (
                select(func.count(FaceTable.id))
                .where(FaceTable.person_id == EntityTable.id, FaceTable.date_rejected.is_(None))
                .scalar_subquery()
            )
            order = [desc(EntityTable.is_verified), desc(is_named), desc(face_count), asc(name)]
        else:
            sort_column = {
                PersonSortField.NAME: name,
                PersonSortField.DATE_CREATED: EntityTable.date_created,
                PersonSortField.DATE_UPDATED: EntityTable.date_updated,
            }[request.sort_by]
            direction = desc if request.sort_order == SortOrder.DESC else asc
            # Unnamed face clusters sort after every named person, whichever way names run.
            order = [desc(is_named), direction(sort_column).nulls_last()]

        rows = await self.session.execute(
            _people()
            .where(*where_clause)
            .order_by(*order, EntityTable.id)
            .offset((request.page - 1) * request.limit)
            .limit(request.limit)
        )
        return PaginatedPersonsResponse(
            total=total_count,
            page=request.page,
            limit=request.limit,
            data=[person_from_rows(*row) for row in rows.all()],
        )

    async def suggest_merge_candidates(
        self, *, person_id: str, min_similarity: float = 0.5, limit: int = 8
    ) -> list[PersonMergeSuggestion]:
        """Other persons whose representative faces resemble this person's, most similar first.

        For each of this person's representative faces, the nearest representative faces of other
        persons (quantized shortlist, re-ranked exactly; `postgres/vectors.py`); each person keeps their
        best similarity. Returns nothing if this person has no representative face with an embedding.
        """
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
            if embedding is None:
                continue
            vector = [float(x) for x in embedding]
            distance = FaceTable.embedding.max_inner_product(vector)
            window = nearest(
                id_column=FaceTable.id,
                embedding=FaceTable.embedding,
                distance=distance,
                query=vector,
                dims=FACE_EMBEDDING_DIMENSION,
                where=others,
                limit=max(WINDOW, limit),
                oversample=FACE_OVERSAMPLE,
            )
            rows = await self.session.execute(
                select(FaceTable.person_id, -distance).where(FaceTable.id.in_(window), distance <= -min_similarity)
            )
            for other_id, similarity in rows.tuples():
                best[other_id] = max(best.get(other_id, similarity), similarity)
        ranked = sorted(best.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]
        persons = {
            entity.id: person_from_rows(entity, person)
            for entity, person in (
                await self.session.execute(_people().where(EntityTable.id.in_([p for p, _ in ranked])))
            ).all()
        }
        return [
            PersonMergeSuggestion(
                **persons[other_id].model_dump(),
                similarity_score=max(0.0, min(1.0, float(similarity))),
            )
            for other_id, similarity in ranked
            if other_id in persons
        ]
