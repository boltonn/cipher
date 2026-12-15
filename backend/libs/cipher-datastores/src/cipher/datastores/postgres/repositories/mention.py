import bisect
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import String, any_, asc, case, cast, delete, desc, func, or_, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import ARRAY, aggregate_order_by, array_agg
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.mention import MentionRepository
from cipher.datastores.postgres.repositories.name_group import refresh_name_groups, stale_name_count
from cipher.datastores.postgres.tables.entity_match import EntityMatchTable
from cipher.datastores.postgres.tables.extracted_text import ExtractedTextTable
from cipher.datastores.postgres.tables.file import outside_source_tags
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.tables.name_group import NameGroupTable
from cipher.datastores.postgres.utils import affected_rows, any_of, normalize_name, strip_null_bytes
from cipher.names import is_role_address
from cipher.schemas._base.common import SortOrder
from cipher.schemas.content.email import EmailCountBucket, EmailCountGroupBy, EmailCountRequest, EmailCounts
from cipher.schemas.content.search import CorrespondenceFilters
from cipher.schemas.graph.entity import EntitySortField
from cipher.schemas.graph.entity_match import EntityMatchStatus
from cipher.schemas.graph.mention import (
    HIDEABLE_SOURCE_TAGS,
    MANUAL_EXTRACTOR,
    EntitySourceFile,
    Mention,
    MentionCreate,
    MentionedType,
    MentionProvenance,
    MentionSearchParameters,
    MentionUpdate,
    NamedPerson,
    NamedPersonFiles,
    NameGroupCandidate,
    NameGroupFile,
    NameGroupSummary,
    PaginatedEntitySourceFilesResponse,
    PaginatedMentionsResponse,
    PaginatedNameGroupFilesResponse,
    PaginatedUnresolvedNamesResponse,
    ResolvedName,
    UnresolvedNameGroup,
)
from cipher.schemas.graph.ontology import EntityType, SelectorType
from cipher.schemas.graph.selector import HeaderAddress, SelectorEvidence, SelectorOwner

# Changing any of these is a relabel: the mention becomes analyst-authored.
_LABEL_FIELDS = ("start_offset", "end_offset", "surface_text", "entity_type", "selector_type", "selector_subtype")


def provenance_case():
    """SQL expression mirroring `schemas.graph.mention.mention_provenance` (first match wins)."""
    return case(
        (MentionTable.field_path.like("header.%"), MentionProvenance.EMAIL_HEADER.value),
        (MentionTable.mentioned_type == MentionedType.IMAGE, MentionProvenance.IMAGE.value),
        # jsonb_typeof, not IS NOT NULL: rows written before `none_as_null` hold JSON `null`
        (func.jsonb_typeof(MentionTable.bounding_box) == "object", MentionProvenance.IMAGE.value),
        (MentionTable.mentioned_type == MentionedType.STRUCTURED_FIELD, MentionProvenance.METADATA.value),
        (MentionTable.extractor == "selectors", MentionProvenance.PATTERN.value),
        else_=MentionProvenance.TEXT.value,
    )


# `provenance_case` as raw SQL over alias `m`, for the text()-built queries.
_PROVENANCE_SQL = (
    "CASE WHEN m.field_path LIKE 'header.%' THEN 'email_header' "
    "WHEN m.mentioned_type = 'IMAGE' OR jsonb_typeof(m.bounding_box) = 'object' THEN 'image' "
    "WHEN m.mentioned_type = 'STRUCTURED_FIELD' THEN 'metadata' "
    "WHEN m.extractor = 'selectors' THEN 'pattern' ELSE 'text' END"
)


# ---- correspondence: email header mentions (`field_path` = header.from / header.to[i] / ...) ----

CONTENT_DATE_SQL = "coalesce(et.metadata->>'date_sent', et.metadata->>'date_content_created')"

_ROLE_PATHS = {
    "sender": r"m.field_path ~ '^header\.(from|sender)'",
    "recipient": r"m.field_path ~ '^header\.(to|cc|bcc)\['",
    "participant": "m.field_path LIKE 'header.%'",
}
_PARTY_ROLE = {
    EmailCountGroupBy.SENDER: "sender",
    EmailCountGroupBy.RECIPIENT: "recipient",
    EmailCountGroupBy.CORRESPONDENT: "participant",
}
_PERIOD_LENGTH = {EmailCountGroupBy.YEAR: 4, EmailCountGroupBy.MONTH: 7, EmailCountGroupBy.DAY: 10}
_MAX_PERIODS = 1000


def _identity_sql(key: str) -> str:
    """An entity plus the email/phone/... selectors it `has_selector`."""
    return (
        f"SELECT cast(:{key} AS text) UNION SELECT r.dst_entity_id FROM entity_relationship r "
        f"WHERE r.src_entity_id = :{key} AND r.relationship_type = 'HAS_SELECTOR'"
    )


def correspondence_predicates(
    filters: CorrespondenceFilters, params: dict, *, file_column: str, date_column: str | None = None
) -> list[str]:
    """SQL predicates restricting `file_column` to files matching the correspondence filters.

    Uncorrelated `IN (subquery)` so they sit alongside a pg_search `@@@` or HNSW
    scan in the candidate stage. `date_column` (e.g. `chunk.date_content`) compares
    dates directly instead of through the extracted-text metadata.
    """
    predicates: list[str] = []
    for role, entity_ids in (
        ("sender", filters.sent_from),
        ("recipient", filters.sent_to),
        ("participant", filters.participants),
    ):
        keys = [f"{role}_{index}" for index in range(len(entity_ids or []))]
        params.update(zip(keys, entity_ids or [], strict=True))
        # sender / recipient: any of the ids (one person + their extra addresses);
        # participants: every id must be on the email ("between a and b").
        groups = [keys] if role != "participant" else [[key] for key in keys]
        for group in groups:
            if not group:
                continue
            identity = " UNION ".join(f"({_identity_sql(key)})" for key in group)
            predicates.append(
                f"{file_column} IN (SELECT m.file_id FROM mention m WHERE {_ROLE_PATHS[role]} "
                f"AND m.entity_id IN ({identity}))"
            )

    # The metadata path compares ISO strings (they sort like dates); a timestamptz column takes datetimes.
    def bound(day: date):
        return day.isoformat() if date_column is None else datetime.combine(day, time(), tzinfo=UTC)

    date_value = date_column or CONTENT_DATE_SQL
    date_conditions: list[str] = []
    if filters.date_from:
        params["date_from"] = bound(filters.date_from)
        date_conditions.append(f"{date_value} >= :date_from")
    if filters.date_to:
        params["date_before"] = bound(filters.date_to + timedelta(days=1))
        date_conditions.append(f"{date_value} < :date_before")
    if date_conditions and date_column:
        predicates.extend(date_conditions)
    elif date_conditions:
        predicates.append(
            f"{file_column} IN (SELECT et.file_id FROM extracted_text et WHERE {' AND '.join(date_conditions)})"
        )
    return predicates


def _name_group_filter(dataset_id: str, normalized_value: str, file_ids: list[str] | None) -> list:
    """Unresolved `name` mentions of one value, optionally only in some files."""
    clauses = [
        MentionTable.dataset_id == dataset_id,
        MentionTable.entity_id.is_(None),
        MentionTable.entity_attribute == "name",
        MentionTable.normalized_value == normalized_value,
    ]
    if file_ids is not None:
        clauses.append(any_of(MentionTable.file_id, file_ids))
    return clauses


_NAME_FILES_BASE = """
    FROM mention
    WHERE dataset_id = :ds AND entity_id IS NULL AND entity_attribute = 'name'
      AND normalized_value = :nv AND file_id IS NOT NULL
"""
# Files of a one-word name, and each resolved person in them whose full name it could be short for
# (`Wexley` -> Greg Wexley). Candidates first (few), then only their mentions in those files.
_NAMED_IN_FILES = f"""
m AS (SELECT file_id, count(*) AS n, min(id) AS first_id {_NAME_FILES_BASE} GROUP BY file_id),
cand AS (
    SELECT id, display_name FROM entity
    WHERE entity_type = 'PERSON'
      AND (display_name_normalized LIKE :nv || ' %' OR display_name_normalized LIKE '% ' || :nv)
),
pairs AS (
    SELECT DISTINCT om.file_id, c.id AS entity_id, c.display_name
    FROM cand c JOIN mention om ON om.dataset_id = :ds AND om.entity_id = c.id AND om.entity_attribute = 'name'
    WHERE om.file_id IN (SELECT file_id FROM m)
)"""
_NAME_FILES_SQL = f"""
WITH {_NAMED_IN_FILES},
named AS (
    SELECT m.*, coalesce(
        (SELECT jsonb_agg(jsonb_build_object('entity_id', p.entity_id, 'display_name', p.display_name))
         FROM pairs p WHERE p.file_id = m.file_id),
        '[]'::jsonb
    ) AS named
    FROM m
),
listed AS (SELECT * FROM named WHERE NOT :unclaimed OR jsonb_array_length(named) <> 1)
SELECT l.file_id, f.filename, l.n, fm.context, fm.surface_text, fm.start_offset, l.named,
       count(*) OVER () AS total
FROM listed l JOIN file f ON f.id = l.file_id JOIN mention fm ON fm.id = l.first_id
ORDER BY l.n DESC, f.filename, l.file_id
LIMIT :limit OFFSET :offset
"""
_NAME_PEOPLE_SQL = f"""
WITH {_NAMED_IN_FILES},
alone AS (SELECT file_id FROM pairs GROUP BY file_id HAVING count(*) = 1)
SELECT p.entity_id, p.display_name, array_agg(p.file_id ORDER BY p.file_id) AS file_ids
FROM pairs p JOIN alone USING (file_id)
GROUP BY 1, 2
ORDER BY count(*) DESC, 2
"""


_INLINE_RECOUNT_LIMIT = 2000
"""A queue page recounts up to this many stale names itself (well under a second)."""


def _resolution_filters(table, *, has_resolution: bool | None, entity_id: str | None) -> list:  # noqa: ANN001
    """Pending name-group resolutions for `table`'s (dataset_id, normalized_value): any / none / to one entity."""
    pending = [
        EntityMatchTable.dataset_id == table.dataset_id,
        EntityMatchTable.mention_id.is_(None),
        EntityMatchTable.normalized_value == table.normalized_value,
        EntityMatchTable.status == EntityMatchStatus.PENDING,
    ]
    out = []
    if has_resolution is not None:
        exists = select(EntityMatchTable.id).where(*pending).exists()
        out.append(exists if has_resolution else ~exists)
    if entity_id:
        # only names with a pending resolution to this entity (its "N to resolve" badge)
        out.append(select(EntityMatchTable.id).where(*pending, EntityMatchTable.entity_id == entity_id).exists())
    return out


class PostgresMentionRepository(MentionRepository):
    """Postgres datastore for named-entity mentions."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def add_mention(self, mention: MentionCreate, *, reviewed_by: str | None = None) -> Mention:
        """Insert a single analyst-drawn mention, replacing any mentions its span overlaps."""
        await self._assign_chunk_ids([mention])
        row = MentionTable(**strip_null_bytes(mention.model_dump(by_alias=False)))
        self.session.add(row)
        await self.session.flush()
        await self._delete_overlapping(
            mentioned_type=mention.mentioned_type,
            mentioned_id=mention.mentioned_id,
            start_offset=mention.start_offset,
            end_offset=mention.end_offset,
            keep_mention_id=row.id,
        )
        await self._mark_corrected(
            mentioned_type=mention.mentioned_type, mentioned_id=mention.mentioned_id, reviewed_by=reviewed_by
        )
        result = Mention.model_validate(row)
        await self.session.commit()
        return result

    async def _delete_overlapping(
        self,
        *,
        mentioned_type: MentionedType,
        mentioned_id: str,
        start_offset: int | None,
        end_offset: int | None,
        keep_mention_id: str,
    ) -> None:
        """Delete the other mentions on the same source row whose span overlaps `[start_offset, end_offset)`."""
        if start_offset is None or end_offset is None:
            return
        await self.session.execute(
            delete(MentionTable).where(
                MentionTable.mentioned_type == mentioned_type,
                MentionTable.mentioned_id == mentioned_id,
                MentionTable.start_offset < end_offset,
                MentionTable.end_offset > start_offset,
                MentionTable.id != keep_mention_id,
            )
        )

    async def _mark_corrected(
        self, *, mentioned_type: MentionedType, mentioned_id: str, reviewed_by: str | None
    ) -> None:
        """Flag the text an analyst just corrected a mention in -- its mentions are now worth retraining on."""
        if mentioned_type != MentionedType.EXTRACTED_TEXT:
            return
        await self.session.execute(
            update(ExtractedTextTable)
            .where(ExtractedTextTable.id == mentioned_id)
            .values(
                is_mentions_corrected=True,
                mentions_reviewed_by=reviewed_by,
                date_last_updated=ExtractedTextTable.date_last_updated,
            )
        )

    async def _assign_chunk_ids(self, mentions: list[MentionCreate]) -> None:
        """Materialize the chunk<->mention join: set `chunk_id` on text-anchored mentions.

        For each distinct `file_id`, one query for the file's chunk spans (through
        `duplicate_file_ids`), then bisect each mention's `start_offset` into a
        chunk. `chunk` rows exist regardless of retrieval backend -- the postgres
        backend's rows carry the searchable text/embedding, the elasticsearch
        backend's are identity+span only (`upsert_chunk_spans`) -- so this is
        backend-agnostic. No-op (chunk_id stays null, backfillable) only for a
        file that hasn't been embedded yet.
        """
        pending: dict[str, list[MentionCreate]] = {}
        for m in mentions:
            if m.chunk_id is None and m.file_id and m.start_offset is not None:
                pending.setdefault(m.file_id, []).append(m)
        for file_id, group in pending.items():
            rows = (
                await self.session.execute(
                    text(
                        "SELECT id, start_offset, end_offset FROM chunk "
                        "WHERE NOT is_summary AND (file_id = :f OR duplicate_file_ids @> to_jsonb(cast(:f as text))) "
                        "ORDER BY start_offset"
                    ),
                    {"f": file_id},
                )
            ).all()
            if not rows:
                continue
            starts = [r.start_offset for r in rows]
            ends = [r.end_offset for r in rows]
            for m in group:
                if m.start_offset is None:
                    continue
                i = bisect.bisect_right(starts, m.start_offset) - 1
                if 0 <= i < len(starts) and starts[i] <= m.start_offset < ends[i]:
                    m.chunk_id = rows[i].id

    async def backfill_chunk_ids(self, *, dataset_id: str) -> int:
        """Set `chunk_id` on a dataset's text-anchored mentions that don't have one (end of `embed-text`).

        Set-based: one UPDATE joining `mention` to `chunk` on file + offset
        containment (through `duplicate_file_ids`). For datasets extracted before
        the extract-time assignment, or re-run after a re-embed. Returns rows set.
        """
        # Two equality joins, not one `file_id = ... OR duplicate_file_ids @> ...`: the OR
        # defeats the index and turned a seconds-long update into a many-minute one.
        span = "AND NOT c.is_summary AND m.start_offset >= c.start_offset AND m.start_offset < c.end_offset"
        unlinked = "m.dataset_id = :ds AND m.chunk_id IS NULL AND m.start_offset IS NOT NULL"
        own = await self.session.execute(
            text(
                f"UPDATE mention m SET chunk_id = c.id FROM chunk c WHERE {unlinked} AND c.file_id = m.file_id {span}"
            ),
            {"ds": dataset_id},
        )
        shared = await self.session.execute(
            text(
                "UPDATE mention m SET chunk_id = c.id "
                "FROM chunk c CROSS JOIN LATERAL jsonb_array_elements_text(c.duplicate_file_ids) AS d(file_id) "
                f"WHERE {unlinked} AND c.dataset_id = :ds AND d.file_id = m.file_id {span}"
            ),
            {"ds": dataset_id},
        )
        await self.session.commit()
        return affected_rows(own) + affected_rows(shared)

    async def file_ids_for_values(
        self, *, dataset_id: str | None, values: list[str], provenance: list[MentionProvenance] | None = None
    ) -> list[str]:
        """Files with a mention of every one of `values` (by `normalized_value`, resolved or not).

        Each value also matches its folded-name form, so a typed "Greg W" finds the "greg w" name group.
        `provenance` limits which evidence counts -- body text vs email header vs metadata fields.
        """
        params: dict = {
            "raw": values,
            "folded": [normalize_name(value) for value in values],
            "n": len(set(values)),
        }
        dataset_filter = ""
        if dataset_id:
            dataset_filter = "AND m.dataset_id = :ds"
            params["ds"] = dataset_id
        if provenance:
            params["provenance"] = [p.value for p in provenance]
            dataset_filter += f" AND ({_PROVENANCE_SQL}) = ANY(cast(:provenance AS text[]))"
        rows = await self.session.execute(
            text(
                "SELECT m.file_id FROM mention m "
                "JOIN unnest(cast(:raw AS text[]), cast(:folded AS text[])) WITH ORDINALITY AS v(raw, folded, i) "
                "ON m.normalized_value IN (v.raw, v.folded) "
                f"WHERE m.file_id IS NOT NULL {dataset_filter} "
                "GROUP BY m.file_id HAVING count(DISTINCT v.raw) = :n"
            ),
            params,
        )
        return list(rows.scalars().all())

    async def add_mentions_batch(self, mentions: list[MentionCreate]) -> int:
        """Bulk-insert mentions, returning the number written."""
        if not mentions:
            return 0
        await self._assign_chunk_ids(mentions)
        self.session.add_all([MentionTable(**strip_null_bytes(m.model_dump(by_alias=False))) for m in mentions])
        await self.session.commit()
        return len(mentions)

    async def add_mentions_returning(self, mentions: list[MentionCreate]) -> list[Mention]:
        """Bulk-insert mentions and return the persisted rows (with ids assigned).

        For callers that need the new mention ids straight away -- e.g. to link
        an extractor's relation spans to the mention rows they connect.
        """
        if not mentions:
            return []
        await self._assign_chunk_ids(mentions)
        rows = [MentionTable(**strip_null_bytes(m.model_dump(by_alias=False))) for m in mentions]
        self.session.add_all(rows)
        await self.session.flush()
        out = [Mention.model_validate(r) for r in rows]
        await self.session.commit()
        return out

    async def get_mention(self, mention_id: str) -> Mention | None:
        """Retrieve a mention by ID."""
        result = await self.session.execute(select(MentionTable).where(MentionTable.id == mention_id))
        row = result.scalar_one_or_none()
        return Mention.model_validate(row) if row else None

    async def list_mentions(self, request: MentionSearchParameters) -> PaginatedMentionsResponse:
        """Query mentions with filtering, pagination, and sorting."""
        where = []
        if request.entity_id:
            where.append(MentionTable.entity_id == request.entity_id)
        if request.file_id:
            where.append(MentionTable.file_id == request.file_id)
        if request.dataset_id:
            where.append(MentionTable.dataset_id == request.dataset_id)
        if request.dataset_ids is not None:
            where.append(MentionTable.dataset_id.in_(request.dataset_ids))
        if request.mentioned_type:
            where.append(MentionTable.mentioned_type == request.mentioned_type)
        if request.provenance:
            where.append(provenance_case() == request.provenance.value)
        if request.entity_type:
            where.append(MentionTable.entity_type == request.entity_type)
        if request.entity_attribute:
            where.append(MentionTable.entity_attribute == request.entity_attribute)
        if request.selector_type:
            where.append(MentionTable.selector_type == request.selector_type)
        if request.selector_subtype:
            where.append(MentionTable.selector_subtype == request.selector_subtype)
        if request.normalized_value:
            where.append(MentionTable.normalized_value == request.normalized_value)
        if request.resolved is True:
            where.append(MentionTable.entity_id.is_not(None))
        elif request.resolved is False:
            where.append(MentionTable.entity_id.is_(None))

        count_result = await self.session.execute(select(func.count(MentionTable.id)).where(*where))
        total = count_result.scalar_one()

        sort_column = MentionTable.date_created
        order = desc(sort_column) if request.sort_order == SortOrder.DESC else asc(sort_column)
        stmt = (
            select(MentionTable)
            .where(*where)
            .order_by(order, MentionTable.id)
            .offset((request.page - 1) * request.limit)
            .limit(request.limit)
        )
        result = await self.session.execute(stmt)
        data = [Mention.model_validate(m) for m in result.scalars().all()]
        return PaginatedMentionsResponse(total=total, page=request.page, limit=request.limit, data=data)

    async def entity_sources(
        self, entity_id: str, *, dataset_ids: list[str] | None, page: int = 1, limit: int = 25
    ) -> PaginatedEntitySourceFilesResponse:
        """Every file holding evidence for an entity, whatever found it, newest content first."""
        params: dict = {"entity_id": entity_id, "limit": limit, "offset": (page - 1) * limit}
        dataset_filter = ""
        if dataset_ids is not None:
            params["dataset_ids"] = list(dataset_ids)
            dataset_filter = "AND m.dataset_id = ANY(cast(:dataset_ids AS text[]))"
        sql = f"""
            WITH s AS (
                SELECT m.file_id, array_agg(DISTINCT m.extractor) FILTER (WHERE m.extractor IS NOT NULL) AS extractors,
                       count(*) AS mention_count,
                       min(m.start_offset) FILTER (WHERE m.mentioned_type = 'EXTRACTED_TEXT') AS focus_offset
                FROM mention m
                WHERE m.entity_id = :entity_id AND m.file_id IS NOT NULL {dataset_filter}
                GROUP BY m.file_id
            )
            SELECT s.*, f.dataset_id, f.filename, f.filetype_group, et.metadata->>'title' AS title,
                   {CONTENT_DATE_SQL} AS date_content, count(*) OVER () AS total
            FROM s JOIN file f ON f.id = s.file_id LEFT JOIN extracted_text et ON et.file_id = f.id
            ORDER BY {CONTENT_DATE_SQL} DESC NULLS LAST, f.id
            LIMIT :limit OFFSET :offset
        """
        rows = (await self.session.execute(text(sql), params)).mappings().all()
        return PaginatedEntitySourceFilesResponse(
            total=rows[0]["total"] if rows else 0,
            page=page,
            limit=limit,
            data=[EntitySourceFile.model_validate({**row, "extractors": row["extractors"] or []}) for row in rows],
        )

    async def attach_to_entity(self, mention_id: str, entity_id: str) -> None:
        """Resolve a mention to a canonical entity."""
        await self.session.execute(
            update(MentionTable).where(MentionTable.id == mention_id).values(entity_id=entity_id)
        )
        await self.session.commit()

    async def attach_many(self, mention_ids: list[str], entity_id: str) -> int:
        """Resolve a batch of mentions to one entity (any size: the ids go as one array). Returns rows updated."""
        if not mention_ids:
            return 0
        result = await self.session.execute(
            update(MentionTable)
            .where(MentionTable.id == any_(cast(mention_ids, ARRAY(String))))
            .values(entity_id=entity_id)
            .execution_options(synchronize_session=False)
        )
        await self.session.commit()
        return affected_rows(result)

    async def unresolved_name_groups(self, *, dataset_id: str, entity_types: list[EntityType]) -> list[dict]:
        """Group a dataset's unresolved `name` mentions by name key (`normalized_value`) -- the resolution unit.

        Type is not part of the key: `Corvana` tagged person in one email and organization in
        another is one name. `entity_type` is the most common type among the group's typed
        mentions (None if none are typed); untyped mentions (an email-header display name)
        are included. `from_structured` flags a group with at least one `structured_field`
        mention (e.g. an email header), whose spellings are `own_surface_texts`. Each dict:
        `entity_type`, `normalized_value`, `mention_ids`, `surface_texts`, `from_structured`,
        `own_surface_texts`.
        """
        stmt = (
            select(
                func.mode(type_=MentionTable.entity_type.type)
                .within_group(MentionTable.entity_type)
                .label("entity_type"),
                MentionTable.normalized_value,
                func.array_agg(MentionTable.id).label("mention_ids"),
                func.array_agg(MentionTable.surface_text).label("surface_texts"),
                func.bool_or(MentionTable.mentioned_type == MentionedType.STRUCTURED_FIELD).label("from_structured"),
                func.array_agg(MentionTable.surface_text)
                .filter(MentionTable.mentioned_type == MentionedType.STRUCTURED_FIELD)
                .label("own_surface_texts"),
            )
            .where(
                MentionTable.dataset_id == dataset_id,
                MentionTable.entity_id.is_(None),
                or_(MentionTable.entity_type.in_(entity_types), MentionTable.entity_type.is_(None)),
                MentionTable.entity_attribute == "name",
                MentionTable.normalized_value.is_not(None),
            )
            .group_by(MentionTable.normalized_value)
        )
        rows = (await self.session.execute(stmt)).all()
        return [
            {
                "entity_type": r.entity_type,
                "normalized_value": r.normalized_value,
                "mention_ids": list(r.mention_ids),
                "surface_texts": list(r.surface_texts),
                "from_structured": bool(r.from_structured),
                "own_surface_texts": list(r.own_surface_texts or []),
            }
            for r in rows
        ]

    async def unresolved_name_group_page(
        self,
        *,
        dataset_ids: list[str],
        query: str | None = None,
        has_resolution: bool | None = None,
        entity_id: str | None = None,
        exclude_source_tags: list[str] | None = None,
        ambiguous: bool = False,
        min_mentions: int = 1,
        extractors: list[str] | None = None,
        sort_by: EntitySortField = EntitySortField.EVIDENCE,
        limit: int = 25,
        page: int = 1,
    ) -> PaginatedUnresolvedNamesResponse:
        """Paginated distinct-name view of the review queue.

        One row per dataset and `normalized_value` of an unresolved `name` mention, with the
        most common surface form, how many mentions and files it spans, and one
        context snippet. Strongest evidence first: correspondents (named in an email
        header), then most files, then most mentions. `exclude_source_tags`
        counts only mentions in files carrying none of them, so a name seen only in, say,
        `promotions` mail drops out.

        Read from `name_group` (counted ahead of time) unless `exclude_source_tags` is a set other
        than `HIDEABLE_SOURCE_TAGS`; then counted from the mentions, which takes seconds on millions.
        """
        if not exclude_source_tags or set(exclude_source_tags) == set(HIDEABLE_SOURCE_TAGS):
            return await self._counted_name_group_page(
                dataset_ids=dataset_ids,
                query=query,
                has_resolution=has_resolution,
                entity_id=entity_id,
                visible=bool(exclude_source_tags),
                ambiguous=ambiguous,
                min_mentions=min_mentions,
                extractors=extractors,
                sort_by=sort_by,
                limit=limit,
                page=page,
            )
        where = [
            MentionTable.dataset_id.in_(dataset_ids),
            MentionTable.entity_id.is_(None),
            MentionTable.entity_attribute == "name",
            MentionTable.normalized_value.is_not(None),
        ]
        if query and query.strip():
            where.append(MentionTable.normalized_value.ilike(f"%{query.strip().lower()}%"))
        if exclude_source_tags:
            where.append(outside_source_tags(MentionTable.file_id, exclude_source_tags))
        if extractors:
            where.append(MentionTable.extractor.in_(extractors))
        where += _resolution_filters(MentionTable, has_resolution=has_resolution, entity_id=entity_id)
        marked = (
            select(NameGroupTable.normalized_value)
            .where(
                NameGroupTable.dataset_id == MentionTable.dataset_id,
                NameGroupTable.normalized_value == MentionTable.normalized_value,
                NameGroupTable.is_ambiguous,
            )
            .exists()
        )
        where.append(marked if ambiguous else ~marked)

        # One pass ranks every name and counts them (the total rides along as a window count); the
        # costly display details (most common spelling, a snippet) are only computed for the page.
        ranked = (
            await self.session.execute(
                select(
                    MentionTable.dataset_id,
                    MentionTable.normalized_value,
                    func.count(MentionTable.id).label("mention_count"),
                    func.count(func.distinct(MentionTable.file_id)).label("file_count"),
                    func.coalesce(func.bool_or(MentionTable.field_path.like("header.%")), False).label(
                        "is_correspondent"
                    ),
                    func.count().over().label("total"),
                )
                .where(*where)
                .group_by(MentionTable.dataset_id, MentionTable.normalized_value)
                .having(func.count(MentionTable.id) >= min_mentions)
                .order_by(
                    desc("is_correspondent"),
                    desc("file_count"),
                    desc("mention_count"),
                    asc(text('normalized_value COLLATE "C"')),
                )
                .offset((page - 1) * limit)
                .limit(limit)
            )
        ).all()
        if not ranked:
            total = 0 if page == 1 else await self._name_group_count(where)
            return PaginatedUnresolvedNamesResponse(total=total, page=page, limit=limit, data=[])
        details = {
            (r.dataset_id, r.normalized_value): r
            for r in await self.session.execute(
                select(
                    MentionTable.dataset_id,
                    MentionTable.normalized_value,
                    func.mode().within_group(MentionTable.surface_text).label("surface"),
                    func.min(MentionTable.context.collate("C")).label("sample_context"),
                    # the surface of that same snippet's mention, so it can be highlighted in it
                    array_agg(
                        aggregate_order_by(
                            MentionTable.surface_text, MentionTable.context.collate("C"), MentionTable.id
                        )
                    )[1].label("sample_surface"),
                )
                .where(
                    *where,
                    tuple_(MentionTable.dataset_id, MentionTable.normalized_value).in_(
                        [(r.dataset_id, r.normalized_value) for r in ranked]
                    ),
                )
                .group_by(MentionTable.dataset_id, MentionTable.normalized_value)
            )
        }
        data = []
        for r in ranked:
            d = details[(r.dataset_id, r.normalized_value)]
            data.append(
                UnresolvedNameGroup(
                    dataset_id=r.dataset_id,
                    normalized_value=r.normalized_value,
                    surface=d.surface,
                    mention_count=r.mention_count,
                    file_count=r.file_count,
                    is_correspondent=r.is_correspondent,
                    sample_context=d.sample_context,
                    sample_surface=d.sample_surface,
                )
            )
        return PaginatedUnresolvedNamesResponse(total=ranked[0].total, page=page, limit=limit, data=data)

    async def set_name_group_ambiguous(
        self, *, dataset_id: str, normalized_value: str, is_ambiguous: bool, reviewed_by: str
    ) -> bool:
        """Mark a name group ambiguous, or reopen it; the analyst's decision outlasts resolution runs.

        Its mentions stay unresolved and its suggestions stay, so a mention can still be linked one at a time.
        Returns whether the name group exists.
        """
        result = await self.session.execute(
            update(NameGroupTable)
            .where(NameGroupTable.dataset_id == dataset_id, NameGroupTable.normalized_value == normalized_value)
            .values(is_ambiguous=is_ambiguous, ambiguity_reviewed_by=reviewed_by, date_computed=func.now())
        )
        await self.session.commit()
        return affected_rows(result) > 0

    async def _counted_name_group_page(
        self,
        *,
        dataset_ids: list[str],
        query: str | None,
        has_resolution: bool | None,
        entity_id: str | None,
        visible: bool,
        ambiguous: bool,
        min_mentions: int,
        extractors: list[str] | None,
        sort_by: EntitySortField,
        limit: int,
        page: int,
    ) -> PaginatedUnresolvedNamesResponse:
        """The queue page from `name_group`; recounts first when only a few names are stale (an analyst's edits).

        Many stale names (fresh extraction) wait for the resolution run that follows, so a page never
        recounts a whole dataset.
        """
        if 0 < await stale_name_count(self.session, dataset_ids=dataset_ids) <= _INLINE_RECOUNT_LIMIT:
            await refresh_name_groups(self.session, dataset_ids=dataset_ids)
        g = NameGroupTable
        prefix = "visible_" if visible else ""
        mention_count, file_count, is_correspondent = (
            getattr(g, f"{prefix}mention_count"),
            getattr(g, f"{prefix}file_count"),
            getattr(g, f"{prefix}is_correspondent"),
        )
        where = [g.dataset_id.in_(dataset_ids), mention_count >= max(min_mentions, 1), g.is_ambiguous.is_(ambiguous)]
        if extractors:
            where.append(g.extractors.overlap(extractors))
        if query and query.strip():
            where.append(g.normalized_value.ilike(f"%{query.strip().lower()}%"))
        where += _resolution_filters(g, has_resolution=has_resolution, entity_id=entity_id)
        rows = (
            await self.session.execute(
                select(
                    g.dataset_id,
                    g.normalized_value,
                    getattr(g, f"{prefix}surface").label("surface"),
                    mention_count.label("mention_count"),
                    file_count.label("file_count"),
                    is_correspondent.label("is_correspondent"),
                    getattr(g, f"{prefix}sample_context").label("sample_context"),
                    getattr(g, f"{prefix}sample_surface").label("sample_surface"),
                    func.count().over().label("total"),
                )
                .where(*where)
                .order_by(
                    *{
                        EntitySortField.MENTION_COUNT: [mention_count.desc()],
                        EntitySortField.FILE_COUNT: [file_count.desc(), mention_count.desc()],
                        EntitySortField.DISPLAY_NAME: [],
                    }.get(sort_by, [is_correspondent.desc(), file_count.desc(), mention_count.desc()]),
                    g.normalized_value.collate("C"),
                )
                .offset((page - 1) * limit)
                .limit(limit)
            )
        ).all()
        total = (
            rows[0].total
            if rows
            else (await self.session.execute(select(func.count()).select_from(g).where(*where))).scalar_one()
        )
        return PaginatedUnresolvedNamesResponse(
            total=total,
            page=page,
            limit=limit,
            data=[
                UnresolvedNameGroup.model_validate({k: v for k, v in r._mapping.items() if k != "total"}) for r in rows
            ],
        )

    async def _name_group_count(self, where: list) -> int:
        """How many name groups match `where` (for a page past the end)."""
        grouped = (
            select(MentionTable.dataset_id)
            .where(*where)
            .group_by(MentionTable.dataset_id, MentionTable.normalized_value)
        )
        return (await self.session.execute(select(func.count()).select_from(grouped.subquery()))).scalar_one()

    async def attach_names(
        self, *, dataset_id: str, normalized_value: str, entity_id: str, file_ids: list[str] | None = None
    ) -> int:
        """Resolve every unresolved `name` mention of one normalized value (in `file_ids`, if given) to an entity."""
        result = await self.session.execute(
            update(MentionTable)
            .where(*_name_group_filter(dataset_id, normalized_value, file_ids))
            .values(entity_id=entity_id)
        )
        await self.session.commit()
        return affected_rows(result)

    async def delete_names(self, *, dataset_id: str, normalized_value: str, file_ids: list[str] | None = None) -> int:
        """Discard every unresolved `name` mention of one value (in `file_ids`, if given): 'not an entity'."""
        result = await self.session.execute(
            delete(MentionTable).where(*_name_group_filter(dataset_id, normalized_value, file_ids))
        )
        await self.session.commit()
        return affected_rows(result)

    async def name_group_files(
        self,
        *,
        dataset_id: str,
        normalized_value: str,
        unclaimed: bool = False,
        limit: int = 10,
        page: int = 1,
    ) -> PaginatedNameGroupFilesResponse:
        """Files holding a name group's unresolved mentions, most mentions first.

        Each carries the full person names in it that the name could stand for (`Daniel` -> Daniel
        Park named in that file). `unclaimed` leaves out the files where exactly one is named -- those
        are decided together per person (`name_group_named_people`).
        """
        params = {
            "ds": dataset_id,
            "nv": normalized_value,
            "unclaimed": unclaimed,
            "limit": limit,
            "offset": (page - 1) * limit,
        }
        rows = (await self.session.execute(text(_NAME_FILES_SQL), params)).mappings().all()
        return PaginatedNameGroupFilesResponse(
            total=rows[0]["total"] if rows else 0,
            page=page,
            limit=limit,
            data=[
                NameGroupFile(
                    file_id=r["file_id"],
                    filename=r["filename"],
                    mention_count=r["n"],
                    context=r["context"],
                    surface=r["surface_text"],
                    start_offset=r["start_offset"],
                    named_people=[NamedPerson(**p) for p in r["named"]],
                )
                for r in rows
            ],
        )

    async def name_group_named_people(self, *, dataset_id: str, normalized_value: str) -> list[NamedPersonFiles]:
        """Each person named in full in a one-word name's files, with the files where they are the only one.

        `Wexley` in 300 files, 180 of them also naming Greg Wexley and no other Wexley: one decision for
        those 180. Files naming two candidates are left to decide one by one.
        """
        rows = await self.session.execute(text(_NAME_PEOPLE_SQL), {"ds": dataset_id, "nv": normalized_value})
        return [NamedPersonFiles(**row) for row in rows.mappings()]

    async def delete_by_entity(self, entity_id: str) -> int:
        """Discard every mention resolved to one entity (analyst marks the entity invalid)."""
        result = await self.session.execute(delete(MentionTable).where(MentionTable.entity_id == entity_id))
        await self.session.commit()
        return affected_rows(result)

    async def has_extractor_mentions(self, *, mentioned_id: str, extractor: str) -> bool:
        """Whether one extractor already wrote mentions for this evidence row (re-run guard)."""
        stmt = select(
            select(MentionTable.id)
            .where(MentionTable.mentioned_id == mentioned_id, MentionTable.extractor == extractor)
            .exists()
        )
        return bool((await self.session.execute(stmt)).scalar())

    async def extractor_mentions(self, *, mentioned_id: str, extractor: str) -> list[Mention]:
        """Every mention one extractor wrote for this evidence row."""
        rows = await self.session.execute(
            select(MentionTable).where(MentionTable.mentioned_id == mentioned_id, MentionTable.extractor == extractor)
        )
        return [Mention.model_validate(row) for row in rows.scalars()]

    async def delete_extractor_mentions(self, *, mentioned_id: str, extractor: str) -> int:
        """Drop one extractor's mentions for this evidence row ahead of a re-extraction. Does not commit."""
        result = await self.session.execute(
            delete(MentionTable).where(MentionTable.mentioned_id == mentioned_id, MentionTable.extractor == extractor)
        )
        return affected_rows(result)

    async def unambiguous_name_entities(self, *, dataset_id: str, extractor: str) -> dict[tuple[str, str], str]:
        """`(entity_type, normalized_value)` -> entity, for names whose resolved mentions all point at one entity."""
        rows = await self.session.execute(
            select(MentionTable.entity_type, MentionTable.normalized_value, func.min(MentionTable.entity_id))
            .where(
                MentionTable.dataset_id == dataset_id,
                MentionTable.extractor == extractor,
                MentionTable.entity_id.is_not(None),
                MentionTable.normalized_value.is_not(None),
            )
            .group_by(MentionTable.entity_type, MentionTable.normalized_value)
            .having(func.count(func.distinct(MentionTable.entity_id)) == 1)
        )
        return {
            (str(entity_type), value): entity_id
            for entity_type, value, entity_id in rows.tuples()
            if value is not None and entity_id is not None
        }

    async def text_spans(self, *, mentioned_id: str) -> list[tuple[int, int]]:
        """`(start, end)` of every mention anchored in this text, whoever wrote it."""
        rows = await self.session.execute(
            select(MentionTable.start_offset, MentionTable.end_offset).where(
                MentionTable.mentioned_id == mentioned_id, MentionTable.start_offset.is_not(None)
            )
        )
        return [(start, end) for start, end in rows.tuples() if start is not None and end is not None]

    async def selector_spans(
        self, mentioned_ids: list[str], *, selector_types: Sequence[SelectorType]
    ) -> dict[str, list[tuple[int, int]]]:
        """`(start, end)` of the selectors of these types found in each of these texts, by text id."""
        rows = await self.session.execute(
            select(MentionTable.mentioned_id, MentionTable.start_offset, MentionTable.end_offset).where(
                MentionTable.mentioned_id.in_(mentioned_ids),
                MentionTable.selector_type.in_(list(selector_types)),
                MentionTable.start_offset.is_not(None),
            )
        )
        spans: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for mentioned_id, start, end in rows.tuples():
            if start is not None and end is not None:
                spans[mentioned_id].append((start, end))
        return spans

    async def extractor_offsets(self, *, mentioned_id: str, extractor: str) -> set[tuple[str | None, int]]:
        """`(selector_type, start_offset)` of every span one extractor already wrote for this evidence row."""
        rows = await self.session.execute(
            select(MentionTable.selector_type, MentionTable.start_offset).where(
                MentionTable.mentioned_id == mentioned_id,
                MentionTable.extractor == extractor,
                MentionTable.start_offset.is_not(None),
            )
        )
        return {(selector_type, start) for selector_type, start in rows.tuples() if start is not None}

    async def update_mention(
        self, mention_id: str, data: MentionUpdate, *, reviewed_by: str | None = None
    ) -> Mention | None:
        """Patch a mention (analyst relabel/correction).

        A changed span or type makes it analyst-authored (`extractor = manual`) and flags its
        text as corrected; a moved span replaces any mentions it now overlaps.
        """
        patch = strip_null_bytes(data.model_dump(exclude_unset=True, by_alias=False))
        current = await self.get_mention(mention_id)
        if current is None or not patch:
            return current
        if any(field in patch and patch[field] != getattr(current, field) for field in _LABEL_FIELDS):
            patch |= {"extractor": MANUAL_EXTRACTOR, "extraction_model": None, "extraction_confidence": None}
            await self._mark_corrected(
                mentioned_type=current.mentioned_type, mentioned_id=current.mentioned_id, reviewed_by=reviewed_by
            )
        if "start_offset" in patch or "end_offset" in patch:
            span = {key: patch.get(key, getattr(current, key)) for key in ("start_offset", "end_offset")}
            moved = MentionCreate.model_validate({**current.model_dump(by_alias=False), **span, "chunk_id": None})
            await self._assign_chunk_ids([moved])
            patch["chunk_id"] = moved.chunk_id
            await self._delete_overlapping(
                mentioned_type=current.mentioned_type,
                mentioned_id=current.mentioned_id,
                keep_mention_id=mention_id,
                **span,
            )
        stmt = update(MentionTable).where(MentionTable.id == mention_id).values(**patch).returning(MentionTable)
        result = await self.session.execute(stmt)
        row = result.scalar_one_or_none()
        mention = Mention.model_validate(row) if row else None
        await self.session.commit()
        return mention

    async def delete_mention(self, mention_id: str, *, reviewed_by: str | None = None) -> bool:
        """Delete a single mention by id (analyst says it isn't one), flagging its text as corrected."""
        current = await self.get_mention(mention_id)
        if current is None:
            return False
        await self.session.execute(delete(MentionTable).where(MentionTable.id == mention_id))
        await self._mark_corrected(
            mentioned_type=current.mentioned_type, mentioned_id=current.mentioned_id, reviewed_by=reviewed_by
        )
        await self.session.commit()
        return True

    async def delete_by_dataset_id(self, dataset_id: str) -> int:
        """Delete all mentions for a dataset (used by reset-entities)."""
        result = await self.session.execute(delete(MentionTable).where(MentionTable.dataset_id == dataset_id))
        await self.session.commit()
        return affected_rows(result)

    async def count_emails(self, request: EmailCountRequest) -> EmailCounts:
        """Count distinct emails matching `request`, bucketed by party or period.

        Reads the `header.*` structured-field mentions `extract-selectors` writes per
        header slot (the address selector + a display-name mention `resolve-entities`
        links to a person/org), so a person or an address can be the filter or bucket.
        """
        params: dict = {"limit": request.limit}
        where = ["f.filetype_group = 'email'", *correspondence_predicates(request, params, file_column="f.id")]
        if request.dataset_id:
            params["dataset_id"] = request.dataset_id
            where.append("f.dataset_id = :dataset_id")
        if request.dataset_ids is not None:
            params["dataset_ids"] = list(request.dataset_ids)
            where.append("f.dataset_id = ANY(cast(:dataset_ids AS text[]))")
        emails_cte = (
            "emails AS (SELECT f.id AS file_id, coalesce(et.metadata->>'meaningful_hash', et.metadata->>'message_id', f.sha256) AS message_key, "
            f"{CONTENT_DATE_SQL} AS date_sent FROM file f JOIN extracted_text et ON et.file_id = f.id "
            f"WHERE {' AND '.join(where)})"
        )
        total = (
            await self.session.execute(
                text(f"WITH {emails_cte} SELECT count(DISTINCT message_key) FROM emails"), params
            )
        ).scalar_one()

        if request.group_by in _PERIOD_LENGTH:
            params["period_length"] = _PERIOD_LENGTH[request.group_by]
            sql = (
                f"WITH {emails_cte} SELECT substr(date_sent, 1, :period_length) AS key, "
                "count(DISTINCT message_key) AS email_count, min(date_sent) AS date_first, max(date_sent) AS date_last "
                f"FROM emails WHERE date_sent IS NOT NULL GROUP BY 1 ORDER BY 1 LIMIT {_MAX_PERIODS}"
            )
            rows = (await self.session.execute(text(sql), params)).mappings().all()
            buckets = [EmailCountBucket(label=r["key"], **r) for r in rows]
        else:
            buckets = await self._party_buckets(request, params, emails_cte)
        return EmailCounts(total_emails=total, group_by=request.group_by, buckets=buckets)

    async def _party_buckets(self, request: EmailCountRequest, params: dict, emails_cte: str) -> list[EmailCountBucket]:
        """Group by the entity in each header slot of the grouped role.

        A slot resolves to its named entity (person/org from the display name),
        else the owner of its address (`has_selector`), else the address itself.
        """
        seed_keys = [k for k in params if k.startswith(("sender_", "recipient_", "participant_"))]
        # Exclude the filtered parties themselves -- including the owner of a filtered
        # address, so "who does <address> email" doesn't list the address's own person.
        seeds = (
            " UNION ".join(
                f"({_identity_sql(k)}) UNION (SELECT r.src_entity_id FROM entity_relationship r "
                f"WHERE r.dst_entity_id = :{k} AND r.relationship_type = 'HAS_SELECTOR')"
                for k in seed_keys
            )
            or "SELECT NULL::text WHERE false"
        )
        sql = (
            f"WITH {emails_cte}, "
            "slots AS (SELECT m.file_id, m.field_path, "
            "  max(m.entity_id) FILTER (WHERE m.selector_type IS NULL) AS named_id, "
            "  max(m.entity_id) FILTER (WHERE m.selector_type IS NOT NULL) AS address_id "
            "  FROM mention m JOIN emails e ON e.file_id = m.file_id "
            f"  WHERE {_ROLE_PATHS[_PARTY_ROLE[request.group_by]]} AND m.entity_id IS NOT NULL "
            "  GROUP BY m.file_id, m.field_path), "
            "keyed AS (SELECT s.file_id, s.address_id, coalesce(s.named_id, owner.src_entity_id, s.address_id) AS key "
            "  FROM slots s LEFT JOIN LATERAL (SELECT r.src_entity_id FROM entity_relationship r "
            "    WHERE r.dst_entity_id = s.address_id AND r.relationship_type = 'HAS_SELECTOR' ORDER BY r.src_entity_id LIMIT 1) "
            "  owner ON true) "
            "SELECT k.key, ent.display_name AS label, lower(ent.entity_type) AS entity_type, "
            "  count(DISTINCT e.message_key) AS email_count, min(e.date_sent) AS date_first, "
            "  max(e.date_sent) AS date_last, "
            "  coalesce(array_agg(DISTINCT addr.display_name COLLATE \"C\") FILTER (WHERE addr.id IS NOT NULL), '{}') AS addresses "
            "FROM keyed k JOIN emails e ON e.file_id = k.file_id JOIN entity ent ON ent.id = k.key "
            "LEFT JOIN entity addr ON addr.id = k.address_id "
            f"WHERE k.key NOT IN ({seeds}) AND (k.address_id IS NULL OR k.address_id NOT IN ({seeds})) "
            'GROUP BY 1, 2, 3 ORDER BY email_count DESC, ent.display_name COLLATE "C", k.key LIMIT :limit'
        )
        rows = (await self.session.execute(text(sql), params)).mappings().all()
        return [EmailCountBucket(**r) for r in rows]

    async def selector_evidence(self, selector_ids: list[str]) -> list[SelectorEvidence]:
        """Header usage and current owners for each selector -- what an analyst weighs before linking it."""
        if not selector_ids:
            return []
        usage = (
            await self.session.execute(
                text(
                    "SELECT a.id, a.display_name, "
                    "(SELECT count(DISTINCT m.file_id) FROM mention m "
                    " WHERE m.entity_id = a.id AND m.field_path LIKE 'header.%') AS email_count, "
                    "(SELECT coalesce((array_agg(n.surface_text ORDER BY n.cnt DESC, n.surface_text COLLATE \"C\"))[1:4], '{}') FROM ("
                    "   SELECT n.surface_text, count(*) AS cnt FROM mention m JOIN mention n "
                    "   ON n.file_id = m.file_id AND n.field_path = m.field_path AND n.selector_type IS NULL "
                    "   WHERE m.entity_id = a.id AND m.field_path LIKE 'header.%' GROUP BY n.surface_text) n) AS names "
                    "FROM entity a WHERE a.id = ANY(cast(:ids AS text[]))"
                ),
                {"ids": selector_ids},
            )
        ).all()
        owners = (
            await self.session.execute(
                text(
                    "SELECT DISTINCT r.dst_entity_id, o.id, o.display_name, lower(r.source) AS source "
                    "FROM entity_relationship r JOIN entity o ON o.id = r.src_entity_id "
                    "WHERE r.relationship_type = 'HAS_SELECTOR' AND r.dst_entity_id = ANY(cast(:ids AS text[]))"
                ),
                {"ids": selector_ids},
            )
        ).all()
        by_selector: dict[str, list[SelectorOwner]] = {}
        for selector_id, owner_id, owner_name, source in owners:
            by_selector.setdefault(selector_id, []).append(
                SelectorOwner(entity_id=owner_id, display_name=owner_name, source=source)
            )
        for linked in by_selector.values():
            linked.sort(key=lambda owner: (owner.display_name.encode(), owner.entity_id, owner.source))
        order = {selector_id: index for index, selector_id in enumerate(selector_ids)}
        return sorted(
            (
                SelectorEvidence(
                    entity_id=row.id,
                    display_name=row.display_name,
                    email_count=row.email_count,
                    names=list(row.names),
                    linked_to=by_selector.get(row.id, []),
                    is_role_address=is_role_address(row.display_name),
                )
                for row in usage
            ),
            key=lambda evidence: order[evidence.entity_id],
        )

    async def file_ids_for_entities(self, *, dataset_id: str | None, entity_ids: list[str]) -> list[str]:
        """Files with a mention resolved to any of `entity_ids`, headers and metadata included."""
        stmt = (
            select(MentionTable.file_id)
            .where(MentionTable.entity_id.in_(entity_ids), MentionTable.file_id.is_not(None))
            .distinct()
        )
        if dataset_id:
            stmt = stmt.where(MentionTable.dataset_id == dataset_id)
        return [file_id for file_id in (await self.session.execute(stmt)).scalars() if file_id is not None]

    async def header_addresses_for_name(
        self, *, name: str, dataset_id: str | None, exclude_owner: str | None = None, limit: int = 6
    ) -> list[HeaderAddress]:
        """Email addresses seen in headers under a display name like `name`, with who owns each.

        The review surface for an identity that isn't (fully) resolved: e.g. "Greg Wexley" as the
        display name on addresses no entity owns, or that are linked to a different entity.
        Addresses owned by `exclude_owner` (the entity already matched) are left out.
        """
        params: dict = {"name": normalize_name(name), "limit": limit, "owner": exclude_owner or ""}
        dataset_filter = ""
        if dataset_id:
            params["dataset_id"] = dataset_id
            dataset_filter = "AND n.dataset_id = :dataset_id"
        sql = f"""
            SELECT a.id AS entity_id, a.display_name AS address,
                   (array_agg(DISTINCT n.surface_text COLLATE "C"))[1:3] AS names,
                   count(DISTINCT n.file_id) AS email_count,
                   (SELECT string_agg(owner_name, ', ' ORDER BY owner_name COLLATE "C") FROM (
                      SELECT DISTINCT o.display_name AS owner_name FROM entity_relationship r
                      JOIN entity o ON o.id = r.src_entity_id
                      WHERE r.dst_entity_id = a.id AND r.relationship_type = 'HAS_SELECTOR') owners) AS linked_to
            FROM mention n
            JOIN mention m ON m.file_id = n.file_id AND m.field_path = n.field_path AND m.selector_type = 'EMAIL'
            JOIN entity a ON a.id = m.entity_id
            WHERE n.field_path LIKE 'header.%' AND n.selector_type IS NULL {dataset_filter}
              AND n.normalized_value % :name AND similarity(n.normalized_value, :name) >= 0.6
              AND a.id <> :owner
              AND a.id NOT IN (SELECT r.dst_entity_id FROM entity_relationship r
                               WHERE r.src_entity_id = :owner AND r.relationship_type = 'HAS_SELECTOR')
            GROUP BY a.id, a.display_name
            ORDER BY email_count DESC, a.id
            LIMIT :limit
        """
        rows = (await self.session.execute(text(sql), params)).mappings().all()
        return [HeaderAddress.model_validate(dict(r)) for r in rows]

    async def name_group(
        self, *, name: str, dataset_id: str | None, candidate_limit: int = 5
    ) -> NameGroupSummary | None:
        """How a name is written across the data, resolved or not: the lead for an identity still under review.

        None when the name is not in the data.
        """
        params: dict = {"raw": name.strip().lower(), "folded": normalize_name(name), "limit": candidate_limit}
        dataset_filter = ""
        if dataset_id:
            params["dataset_id"] = dataset_id
            dataset_filter = "AND dataset_id = :dataset_id"
        counts = (
            await self.session.execute(
                text(
                    "SELECT count(*) AS mentions, count(DISTINCT file_id) AS files, "
                    "count(*) FILTER (WHERE entity_id IS NULL) AS unresolved FROM mention "
                    f"WHERE normalized_value IN (:raw, :folded) {dataset_filter}"
                ),
                params,
            )
        ).one()
        if not counts.mentions:
            return None
        candidates = await self.session.execute(
            text(
                "SELECT e.display_name AS name, round(max(em.similarity_score)::numeric, 2)::float AS score "
                "FROM entity_match em JOIN entity e ON e.id = em.entity_id "
                "WHERE em.normalized_value IN (:raw, :folded) AND em.mention_id IS NULL AND em.status = 'PENDING' "
                f"{dataset_filter.replace('dataset_id', 'em.dataset_id', 1)} "
                'GROUP BY e.display_name ORDER BY score DESC, e.display_name COLLATE "C" LIMIT :limit'
            ),
            params,
        )
        return NameGroupSummary(
            value=params["folded"],
            mentions=counts.mentions,
            files=counts.files,
            unresolved_mentions=counts.unresolved,
            pending_candidates=[NameGroupCandidate.model_validate(dict(r)) for r in candidates.mappings().all()],
        )

    async def names_for_entity(self, entity_id: str, *, limit: int = 50) -> list[ResolvedName]:
        """Name groups resolved to an entity, most mentions first (`is_alias` left for the caller)."""
        rows = await self.session.execute(
            select(
                MentionTable.normalized_value,
                func.mode().within_group(MentionTable.surface_text).label("surface"),
                func.count(MentionTable.id).label("mention_count"),
            )
            .where(
                MentionTable.entity_id == entity_id,
                MentionTable.entity_attribute == "name",
                MentionTable.normalized_value.is_not(None),
            )
            .group_by(MentionTable.normalized_value)
            .order_by(desc("mention_count"))
            .limit(limit)
        )
        return [ResolvedName.model_validate(dict(row._mapping)) for row in rows]
