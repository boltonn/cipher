"""The evidence behind one relationship, derived on read (docs/entities.md §3).

Nothing is copied onto the edge: each kind of evidence is a query over the rows that produced it
(mentions, mention relationships, mapped table rows, faces, accepted suggestions), so it follows
resolution, merges and deletions without upkeep. Only an analyst's own addition is stored, as the
edge's `reviewed_by`. Evidence is looked up from the relationship's type and its two ends, not
from its `source`, so an edge two producers found shows both.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories.mention import first_copy_sql, source_sql
from cipher.schemas.graph.entity_relationship import (
    PaginatedRelationshipEvidence,
    RelationshipCandidateMethod,
    RelationshipEvidence,
    RelationshipEvidenceKind,
    RelationshipEvidenceParameters,
)
from cipher.schemas.graph.ontology import EntityType, RelationshipType

COMMUNICATION_TYPES = frozenset(
    {RelationshipType.EMAILED, RelationshipType.CALLED, RelationshipType.MESSAGED, RelationshipType.PAID}
)

# A stored edge between the two ends, either way round when it is undirected.
_STORED_EDGE = (
    "((r.src_entity_id = ANY(:src) AND r.dst_entity_id = ANY(:dst))"
    " OR (NOT r.directed AND r.src_entity_id = ANY(:dst) AND r.dst_entity_id = ANY(:src)))"
    " AND r.relationship_type = :type"
)

# A text span is shown through its text's earliest copy the reader can see (row-level security filters `file`).
_EXTRACTED = f"""
SELECT 'EXTRACTED' AS kind, coalesce(mr.file_id, {first_copy_sql("mr.text_id")}) AS file_id,
       NULL::timestamptz AS date_observed, mr.context AS snippet,
       mr.extractor AS detail, least(s.start_offset, d.start_offset) AS focus_offset, mr.reviewed_by AS reviewer_id
FROM mention_relationship mr
JOIN mention s ON s.id = mr.src_mention_id
JOIN mention d ON d.id = mr.dst_mention_id
WHERE mr.relationship_type = :type AND mr.is_accepted IS DISTINCT FROM false
  AND ((s.entity_id = ANY(:src) AND d.entity_id = ANY(:dst)) OR (s.entity_id = ANY(:dst) AND d.entity_id = ANY(:src)))
"""

# Each side read once and hash-joined: a nested loop re-reads every recipient mention per email (2.3 s -> 60 ms).
_EMAIL = """
(WITH sent AS MATERIALIZED (
    SELECT file_id FROM mention WHERE entity_id = ANY(:src) AND field_path = 'header.from'
), received AS MATERIALIZED (
    SELECT file_id, field_path FROM mention
    WHERE entity_id = ANY(:dst)
      AND (field_path LIKE 'header.to[%' OR field_path LIKE 'header.cc[%' OR field_path LIKE 'header.bcc[%')
)
SELECT 'EMAIL' AS kind, sent.file_id, NULL::timestamptz AS date_observed, NULL AS snippet,
       string_agg(DISTINCT split_part(split_part(received.field_path, '.', 2), '[', 1), ', ') AS detail,
       NULL::int AS focus_offset, NULL AS reviewer_id
FROM sent JOIN received USING (file_id)
GROUP BY sent.file_id)
"""

_SAME_FIELD = f"""
SELECT 'SAME_FIELD' AS kind, {first_copy_sql("source")} AS file_id, NULL::timestamptz AS date_observed,
       NULL AS snippet, detail, focus_offset, NULL AS reviewer_id
FROM (
    SELECT {source_sql("n")} AS source, min(n.field_path) AS detail, min(n.start_offset) AS focus_offset
    FROM mention n
    JOIN mention a ON a.mentioned_id = n.mentioned_id AND a.file_id IS NOT DISTINCT FROM n.file_id
        AND a.field_path = n.field_path
    WHERE n.entity_id = ANY(:src) AND n.entity_attribute = 'name' AND a.entity_id = ANY(:dst)
    GROUP BY 1
) same_field
"""

_TABLE = f"""
SELECT 'TABLE' AS kind, row_share.key AS file_id, (row_share.value->>'last')::timestamptz AS date_observed,
       NULL AS snippet, row_share.value->>'n' AS detail, NULL::int AS focus_offset, NULL AS reviewer_id
FROM entity_relationship r
CROSS JOIN LATERAL jsonb_each(CASE WHEN jsonb_typeof(r.attributes->'by_file') = 'object'
                                   THEN r.attributes->'by_file' ELSE '{{}}'::jsonb END) AS row_share
WHERE {_STORED_EDGE}
"""

_PHOTO = f"""
SELECT 'PHOTO' AS kind, (SELECT f.id FROM file f WHERE f.sha256 = photo->>'image_id' LIMIT 1) AS file_id,
       i.date_taken AS date_observed, NULL AS snippet, photo->>'basis' AS detail,
       NULL::int AS focus_offset, NULL AS reviewer_id
FROM entity_relationship r
CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(r.attributes->'evidence') = 'array'
                                             THEN r.attributes->'evidence' ELSE '[]'::jsonb END) AS photo
LEFT JOIN image i ON i.id = photo->>'image_id'
WHERE {_STORED_EDGE}
"""

_SUGGESTION = f"""
SELECT 'SUGGESTION' AS kind, {first_copy_sql(source_sql())} AS file_id, c.reviewed_at AS date_observed, c.explanation->>'reason' AS snippet,
       c.method AS detail, m.start_offset AS focus_offset, c.reviewed_by AS reviewer_id
FROM entity_relationship_candidate c
LEFT JOIN mention m ON m.id = c.evidence_mention_id
WHERE c.relationship_type = :type AND c.status = 'CONFIRMED'
  AND ((c.src_entity_id = ANY(:src) AND c.dst_entity_id = ANY(:dst))
       OR (c.src_entity_id = ANY(:dst) AND c.dst_entity_id = ANY(:src)))
"""

_ANALYST = f"""
SELECT 'ANALYST' AS kind, NULL AS file_id, coalesce(r.date_reviewed, r.date_created) AS date_observed,
       NULL AS snippet, NULL AS detail, NULL::int AS focus_offset, r.reviewed_by AS reviewer_id
FROM entity_relationship r
WHERE {_STORED_EDGE} AND (r.reviewed_by IS NOT NULL OR r.source = 'MANUAL')
"""

_PAGE = """
SELECT ev.kind, ev.file_id, coalesce(f.metadata->>'title', f.filename) AS title,
       coalesce(ev.date_observed, (f.metadata->>'date_sent')::timestamptz) AS date_observed, ev.snippet, ev.detail,
       ev.focus_offset, u.name AS reviewer_name
FROM evidence ev
LEFT JOIN file f ON f.id = ev.file_id
LEFT JOIN "user" u ON u.id = ev.reviewer_id
ORDER BY 4 DESC NULLS LAST, ev.kind, ev.file_id
OFFSET :offset LIMIT :limit
"""

_FIELD_LABELS = {
    "header": "email header",
    "contact": "contact card",
    "contacts": "contact card",
    "signature": "email signature",
    "table": "table row",
}
_PHOTO_LABELS = {"verified": "both identified", "potential": "suggested face match"}


def _detail(kind: RelationshipEvidenceKind, raw: str | None) -> str | None:
    """A reader's label for the raw detail each query returns."""
    if raw is None:
        return None
    match kind:
        case RelationshipEvidenceKind.SAME_FIELD:
            return _FIELD_LABELS.get(raw.split(".", 1)[0], raw)
        case RelationshipEvidenceKind.TABLE:
            return f"{raw} rows" if raw != "1" else "1 row"
        case RelationshipEvidenceKind.PHOTO:
            return _PHOTO_LABELS.get(raw, raw)
        case RelationshipEvidenceKind.SUGGESTION:
            return RelationshipCandidateMethod[raw].value.replace("_", " ")
        case RelationshipEvidenceKind.EXTRACTED if raw == "manual":
            return "drawn by an analyst"
    return raw


async def _owned_selectors(session: AsyncSession, entity_id: str) -> set[str]:
    rows = await session.execute(
        text(
            "SELECT dst_entity_id FROM entity_relationship WHERE src_entity_id = :id AND relationship_type = 'HAS_SELECTOR'"
        ),
        {"id": entity_id},
    )
    return set(rows.scalars())


async def _entity_type(session: AsyncSession, entity_id: str) -> EntityType | None:
    name = await session.scalar(text("SELECT entity_type FROM entity WHERE id = :id"), {"id": entity_id})
    return EntityType[name] if name else None


async def _parent_organizations(session: AsyncSession, organization_id: str) -> set[str]:
    """Every organization `organization_id` is a sub-organization of, at any depth."""
    rows = await session.execute(
        text(
            """
            WITH RECURSIVE up(id) AS (
                SELECT dst_entity_id FROM entity_relationship
                WHERE src_entity_id = :id AND relationship_type = 'SUB_ORG_OF'
                UNION
                SELECT r.dst_entity_id FROM entity_relationship r JOIN up ON r.src_entity_id = up.id
                WHERE r.relationship_type = 'SUB_ORG_OF'
            )
            SELECT id FROM up
            """
        ),
        {"id": organization_id},
    )
    return set(rows.scalars())


async def relationship_evidence(
    session: AsyncSession, request: RelationshipEvidenceParameters
) -> PaginatedRelationshipEvidence:
    """Every file, photo and decision behind one relationship, newest first.

    Communication runs between addresses, so for those types (and a person's `member_of` a mailing
    list) each end also stands for the addresses it owns: the graph draws exactly that roll-up.
    """
    relationship_type = request.relationship_type
    posts_to_group = (
        relationship_type == RelationshipType.MEMBER_OF
        and await _entity_type(session, request.dst_entity_id) == EntityType.GROUP
    )
    src, dst = {request.src_entity_id}, {request.dst_entity_id}
    if relationship_type in (RelationshipType.EMPLOYED_BY, RelationshipType.MEMBER_OF) and not posts_to_group:
        # placed in a sub-organization by hand: the email signature still names the parent organization
        dst |= await _parent_organizations(session, request.dst_entity_id)
    if relationship_type in COMMUNICATION_TYPES or posts_to_group:
        src |= await _owned_selectors(session, request.src_entity_id)
        dst |= await _owned_selectors(session, request.dst_entity_id)

    branches = [_EXTRACTED, _TABLE, _SUGGESTION, _ANALYST]
    if relationship_type == RelationshipType.EMAILED or posts_to_group:
        branches.append(_EMAIL)
    if relationship_type == RelationshipType.HAS_SELECTOR:
        branches.append(_SAME_FIELD)
    if relationship_type == RelationshipType.APPEARS_IN_PHOTO_WITH:
        branches.append(_PHOTO)
    evidence = "WITH evidence AS (" + " UNION ALL ".join(branches) + ") "
    params = {"src": list(src), "dst": list(dst), "type": relationship_type.name}

    total = (await session.execute(text(evidence + "SELECT count(*) FROM evidence"), params)).scalar_one()
    rows = await session.execute(
        text(evidence + _PAGE), {**params, "offset": (request.page - 1) * request.limit, "limit": request.limit}
    )
    data = []
    for row in rows.mappings():
        kind = RelationshipEvidenceKind[row["kind"]]
        data.append(RelationshipEvidence(**{**row, "kind": kind, "detail": _detail(kind, row["detail"])}))
    return PaginatedRelationshipEvidence(total=total, page=request.page, limit=request.limit, data=data)
