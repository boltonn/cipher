"""Name-level suggestions: signature / membership relationships whose names are not both settled yet.

A signature says "Nina Abbott-Reyes works at Lambda Labs Inc." long before either name
is resolved to an entity -- most names wait in the Resolve queue. Rather than hide the
relationship until then, it is offered per *name pair*, with what each name might be:
the entity it already resolved to, the resolver's best guess, or the person who owns
the sending address. Accepting settles both names (attach the name group, create the
entity if asked, confirm it) and adds the edge in one step; dismissing leaves the names
in the Resolve queue and never offers the pair again.
"""

from datetime import UTC, datetime

from sqlalchemy import text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.mention_relationship import SIGNATURE_EXTRACTOR
from cipher.datastores.base.name_suggestion import (
    SIGNATURE_PERSON_FIELD,
    SUGGESTION_EXTRACTORS,
    NameSuggestionRepository,
    assemble_suggestions,
    entity_summary,
    recipient_as_person,
    rows_for_units,
    suggestion_lookups,
)
from cipher.datastores.postgres.repositories.entity import PostgresEntityRepository
from cipher.datastores.postgres.repositories.graph import PostgresGraphRepository
from cipher.datastores.postgres.repositories.mention import PostgresMentionRepository
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.mention_relationship import MentionRelationshipTable
from cipher.datastores.postgres.utils import affected_rows
from cipher.schemas.graph.entity import EntityCreate
from cipher.schemas.graph.ontology import EntitySource, RelationshipSource, RelationshipType
from cipher.schemas.graph.organization import (
    NameSuggestion,
    NameSuggestionAccept,
    NameSuggestionAccepted,
)

# signature relations with at least one unsettled end, not yet reviewed
_RELATIONS = text(
    """
    -- signature and membership relations are per copy: one dataset each
    SELECT mr.id, mr.dataset_ids[1] AS dataset_id, mr.relationship_type, mr.extractor, mr.attributes->>'role' AS role,
           -- header names (membership recipients) are untyped; the relationship fixes the ends' types
           COALESCE(s.entity_type, CASE mr.relationship_type WHEN 'SUB_ORG_OF' THEN 'ORGANIZATION' ELSE 'PERSON' END)
             AS s_type,
           s.normalized_value AS s_nv, s.surface_text AS s_text, s.entity_id AS s_eid, s.context AS s_context,
           s.file_id AS file_id, recipient_owner.id AS s_owner_id,
           COALESCE(t.entity_type, 'ORGANIZATION') AS t_type, t.normalized_value AS t_nv, t.surface_text AS t_text, t.entity_id AS t_eid
    FROM mention_relationship mr
    JOIN mention s ON s.id = mr.src_mention_id
    JOIN mention t ON t.id = mr.dst_mention_id
    -- a membership's person end is the To address: offer whoever owns it
    LEFT JOIN LATERAL (
        SELECT r.src_entity_id AS id FROM entity_relationship r
        JOIN entity p ON p.id = r.src_entity_id AND p.entity_type = 'PERSON'
        WHERE s.entity_type = 'SELECTOR' AND r.dst_entity_id = s.entity_id AND r.relationship_type = 'HAS_SELECTOR'
        ORDER BY r.source = 'MANUAL' DESC, r.id LIMIT 1
    ) recipient_owner ON true
    WHERE mr.extractor = ANY(CAST(:extractors AS text[])) AND mr.date_reviewed IS NULL
      AND mr.relationship_type IN ('EMPLOYED_BY', 'MEMBER_OF', 'SUB_ORG_OF')
      AND (s.entity_type = 'SELECTOR' OR s.entity_id IS NULL OR t.entity_id IS NULL)
      AND (CAST(:dataset_ids AS text[]) IS NULL OR mr.dataset_ids && CAST(:dataset_ids AS text[]))
    """
)
# the resolver's top pending guess per name group
_GUESSES = text(
    """
    SELECT DISTINCT ON (em.dataset_id, em.normalized_value, e.entity_type)
           em.dataset_id, em.normalized_value, e.entity_type, em.similarity_score,
           e.id, e.display_name, e.is_verified
    FROM entity_match em JOIN entity e ON e.id = em.entity_id
    WHERE em.mention_id IS NULL AND em.provisional_entity_id IS NULL AND em.status = 'PENDING'
      AND em.normalized_value = ANY(CAST(:names AS text[]))
    ORDER BY em.dataset_id, em.normalized_value, e.entity_type, em.similarity_score DESC, em.id
    """
)
# who owns the sending address the signature was confirmed against (has_selector)
_OWNERS = text(
    """
    SELECT m.file_id, m.surface_text AS address, p.id, p.display_name, p.is_verified
    FROM mention m
    JOIN entity_relationship r ON r.dst_entity_id = m.entity_id AND r.relationship_type = 'HAS_SELECTOR'
    JOIN entity p ON p.id = r.src_entity_id AND p.entity_type = 'PERSON'
    WHERE m.extractor = :extractor AND m.field_path = :person_field AND m.selector_type = 'EMAIL'
      AND m.mentioned_type = 'STRUCTURED_FIELD' AND m.file_id = ANY(CAST(:file_ids AS text[]))
    ORDER BY m.file_id, m.id DESC, p.id DESC
    """
)
# unresolved name mentions per name, counted ahead of time (`name_group`; a name with none has no row)
_UNRESOLVED_COUNTS = text(
    """
    SELECT dataset_id, normalized_value, mention_count FROM name_group
    WHERE normalized_value = ANY(CAST(:names AS text[])) AND mention_count > 0
    """
)
_ENTITIES = text(
    """
    SELECT id, entity_type, display_name, is_verified, is_provisional
    FROM entity WHERE id = ANY(CAST(:ids AS text[]))
    """
)
# close the name group's pending review rows now that the reviewer settled it
_CLOSE_GROUP = text(
    """
    UPDATE entity_match SET status = CASE WHEN entity_id = :entity_id THEN 'CONFIRMED' ELSE 'REJECTED' END,
           reviewed_by = :reviewed_by, reviewed_at = now(), decision_source = 'analyst'
    WHERE dataset_id = :dataset_id AND mention_id IS NULL AND normalized_value = :normalized_value
      AND status = 'PENDING'
    """
)


class PostgresNameSuggestionRepository(NameSuggestionRepository):
    """Name-level signature suggestions: list, accept, dismiss."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_suggestions(
        self, *, unit_ids: set[str] | None = None, dataset_ids: list[str] | None = None
    ) -> list[NameSuggestion]:
        """Suggestions whose organization end is (or is guessed to be) one of `unit_ids`.

        `unit_ids=None` returns the ones whose organization end has no entity and no guess at all --
        organizations that so far exist only as a name in signatures. A name proposed as a sub-unit
        of an in-scope unit brings its own people along.
        """
        rows = (
            (
                await self.session.execute(
                    _RELATIONS, {"extractors": list(SUGGESTION_EXTRACTORS), "dataset_ids": dataset_ids}
                )
            )
            .mappings()
            .all()
        )
        if not rows:
            return []
        rows = [recipient_as_person(dict(r)) for r in rows]
        guesses = {
            (g.dataset_id, g.normalized_value, g.entity_type): (
                entity_summary(g.id, g.entity_type, g.display_name, g.is_verified),
                g.similarity_score,
            )
            for g in (
                await self.session.execute(
                    _GUESSES, {"names": sorted({r["t_nv"] for r in rows} | {r["s_nv"] for r in rows})}
                )
            ).all()
        }
        rows = rows_for_units(rows, guesses=guesses, unit_ids=unit_ids)
        if not rows:
            return []
        names, file_ids, entity_ids = suggestion_lookups(rows)
        unresolved = {
            (d, nv): n for d, nv, n in (await self.session.execute(_UNRESOLVED_COUNTS, {"names": names})).all()
        }
        owners = {
            o.file_id: (entity_summary(o.id, "PERSON", o.display_name, o.is_verified), o.address)
            for o in (
                await self.session.execute(
                    _OWNERS,
                    {
                        "extractor": SIGNATURE_EXTRACTOR,
                        "person_field": SIGNATURE_PERSON_FIELD,
                        "file_ids": file_ids,
                    },
                )
            ).all()
        }
        entities = {
            e.id: (entity_summary(e.id, e.entity_type, e.display_name, e.is_verified), e.is_provisional)
            for e in (await self.session.execute(_ENTITIES, {"ids": entity_ids})).all()
        }

        return assemble_suggestions(
            rows=rows, guesses=guesses, unresolved=unresolved, owners=owners, entities=entities, unit_ids=unit_ids
        )

    async def accept(self, decision: NameSuggestionAccept, *, reviewed_by: str | None) -> NameSuggestionAccepted:
        """Settle both names (attach, create if asked, confirm), add the edge, and retire the suggestion."""
        entities = PostgresEntityRepository(session=self.session)
        mentions = PostgresMentionRepository(session=self.session)
        created: list[str] = []
        settled: list[str] = []
        for choice in (decision.source, decision.target):
            entity_id = choice.entity_id
            if entity_id is None:
                entity = await entities.create_entity(
                    EntityCreate(
                        dataset_ids=[decision.dataset_id],
                        entity_type=choice.entity_type,
                        display_name=choice.display_name.strip(),
                        source=EntitySource.EXTRACTION,
                    )
                )
                entity_id = entity.id
                created.append(entity_id)
            await mentions.attach_names(
                dataset_id=decision.dataset_id, normalized_value=choice.normalized_value, entity_id=entity_id
            )
            await entities.promote_entity(entity_id, reviewed_by=reviewed_by)
            await self.session.execute(
                _CLOSE_GROUP,
                {
                    "entity_id": entity_id,
                    "reviewed_by": reviewed_by,
                    "dataset_id": decision.dataset_id,
                    "normalized_value": choice.normalized_value,
                },
            )
            settled.append(entity_id)
        source_id, target_id = settled

        if decision.relationship_type == RelationshipType.SUB_ORG_OF:
            await entities.set_organization_parent(source_id, target_id, reviewed_by=reviewed_by)
        else:
            insert = pg_insert(EntityRelationshipTable).values(
                dataset_ids=[decision.dataset_id],
                src_entity_id=source_id,
                dst_entity_id=target_id,
                relationship_type=decision.relationship_type,
                directed=True,
                source=RelationshipSource.EXTRACTION,
                attributes={"role": decision.role} if decision.role else {},
                reviewed_by=reviewed_by,
                date_reviewed=datetime.now(UTC),
            )
            await self.session.execute(
                insert.on_conflict_do_update(
                    constraint="uq_entity_relationship_triple",
                    set_={
                        "attributes": EntityRelationshipTable.attributes.op("||")(insert.excluded.attributes),
                        "reviewed_by": insert.excluded.reviewed_by,
                        "date_reviewed": insert.excluded.date_reviewed,
                    },
                )
            )
        await self._mark_reviewed(decision.mention_relationship_ids, is_accepted=True, reviewed_by=reviewed_by)
        await PostgresGraphRepository(session=self.session).link_header_selectors(decision.dataset_id)
        return NameSuggestionAccepted(
            source_entity_id=source_id, target_entity_id=target_id, created_entity_ids=created
        )

    async def dismiss(self, mention_relationship_ids: list[str], *, reviewed_by: str | None = None) -> int:
        """Never offer these again; the names themselves stay in the Resolve queue."""
        return await self._mark_reviewed(mention_relationship_ids, is_accepted=False, reviewed_by=reviewed_by)

    async def _mark_reviewed(self, ids: list[str], *, is_accepted: bool, reviewed_by: str | None) -> int:
        result = await self.session.execute(
            update(MentionRelationshipTable)
            .where(MentionRelationshipTable.id.in_(ids), MentionRelationshipTable.extractor.in_(SUGGESTION_EXTRACTORS))
            .values(date_reviewed=datetime.now(UTC), is_accepted=is_accepted, reviewed_by=reviewed_by)
        )
        await self.session.commit()
        return affected_rows(result)
