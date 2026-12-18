"""People's phones from mail addressed to them, and what each person's phones are for.

Runs in `resolve-entities`' links step, after header addresses are linked to their owners:

1. **Addressed to them.** Itineraries, bookings, receipts and notices list the customer's own details:
   `Travelers: Greg Wexley … Home phone: …`, `under the name Greg and phone number …`. In an email sent to
   an address a person owns (To / Cc) by a sender who is not a known person, a phone whose own line labels it
   a phone (`is_phone_label`, never a fax) and whose name written last before it, within `NAME_WINDOW`, is that
   person (any spelling, or a first name / nickname that fits) is theirs. Mail between people is skipped: email
   signatures and quoted reply headers put the sender's numbers next to the reader's name. So is a number
   before the name (`… Phone: 555-0100 | Dear Greg`: the sender's letterhead). A number someone else already
   has is left alone. Each person/phone pair becomes an `addressed_to`
   suggestion; when two or more senders (by domain) list it, it is linked straight away (a confirmed
   suggestion plus the `has_selector` edge), which the analyst can delete. Either way it is decided once:
   a deleted link or a rejected suggestion is not proposed again.
2. **Phone kinds.** Each person's phone (edge or pending suggestion) without a `phone_kind` gets the one its
   labels agree on across the dataset (`Home phone:`, `Cell`, `Fax`; `phone_label_kind`), when at least two
   in three labelled sightings agree. An analyst's edge is never changed.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from loguru import logger
from pyselectors.phone_labels import LABEL_WINDOW, is_phone_label, phone_label_kind
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.entity_relationship_candidate import EntityRelationshipCandidateTable
from cipher.names import short_name_refers_to
from cipher.schemas._base.review import ReviewStatus
from cipher.schemas.graph.entity_relationship import RelationshipCandidateMethod
from cipher.schemas.graph.ontology import PhoneKind, RelationshipSource, RelationshipType

NAME_WINDOW = 160  # characters from the customer's name to the phone listed after it
SENDERS_TO_LINK = 2  # distinct sender domains that link a phone without review

_BEFORE = f"substr(t.content, greatest(m.start_offset - {LABEL_WINDOW}, 0) + 1, m.start_offset - greatest(m.start_offset - {LABEL_WINDOW}, 0))"
_DATE_SENT = (
    "CASE WHEN f.metadata->>'date_sent' ~ '^\\d{4}-\\d{2}-\\d{2}' THEN (f.metadata->>'date_sent')::timestamptz END"
)

_RECIPIENTS_SQL = """
SELECT DISTINCT h.file_id, r.src_entity_id AS person_id, p.display_name
FROM mention h
JOIN entity_relationship r ON r.dst_entity_id = h.entity_id AND r.relationship_type = 'HAS_SELECTOR'
JOIN entity p ON p.id = r.src_entity_id AND p.entity_type = 'PERSON'
WHERE h.dataset_ids @> ARRAY[CAST(:ds AS text)] AND h.extractor = 'email_headers' AND h.selector_type = 'EMAIL'
  AND (h.field_path LIKE 'header.to%' OR h.field_path LIKE 'header.cc%')
  AND NOT EXISTS (  -- mail between people: signatures and quoted replies put others' phones by their names
      SELECT 1 FROM mention f
      JOIN entity_relationship fr ON fr.dst_entity_id = f.entity_id AND fr.relationship_type = 'HAS_SELECTOR'
      JOIN entity fp ON fp.id = fr.src_entity_id AND fp.entity_type = 'PERSON'
      WHERE f.file_id = h.file_id AND f.extractor = 'email_headers' AND f.selector_type = 'EMAIL'
        AND f.field_path LIKE 'header.from%'
  )
"""
_SENDERS_SQL = """
SELECT DISTINCT file_id, split_part(normalized_value, '@', 2) AS domain
FROM mention
WHERE dataset_ids @> ARRAY[CAST(:ds AS text)] AND extractor = 'email_headers' AND selector_type = 'EMAIL'
  AND field_path LIKE 'header.from%' AND file_id = ANY(:files)
"""
_PHONES_SQL = f"""
SELECT m.id, f.id AS file_id, m.mentioned_id AS text_id, m.entity_id AS phone_id, m.start_offset, m.end_offset,
       {_BEFORE} AS before, {_DATE_SENT} AS date_sent
FROM file f
JOIN mention m ON m.mentioned_id = f.text_id AND (m.file_id IS NULL OR m.file_id = f.id)
JOIN extracted_text t ON t.id = m.mentioned_id
WHERE f.id = ANY(:files) AND m.selector_type = 'PHONE' AND m.mentioned_type = 'EXTRACTED_TEXT'
  AND m.entity_id IS NOT NULL AND m.start_offset IS NOT NULL
"""
_NAMES_SQL = """
SELECT m.mentioned_id AS text_id, m.start_offset, m.end_offset, m.surface_text, m.entity_id
FROM mention m LEFT JOIN entity e ON e.id = m.entity_id
WHERE m.mentioned_type = 'EXTRACTED_TEXT' AND m.mentioned_id = ANY(:texts)
  AND m.entity_attribute = 'name' AND m.start_offset IS NOT NULL
  AND coalesce(e.entity_type, m.entity_type) = 'PERSON'
"""
_DECIDED_SQL = """
SELECT r.src_entity_id, r.dst_entity_id FROM entity_relationship r
WHERE r.relationship_type = 'HAS_SELECTOR' AND r.dst_entity_id = ANY(:phones)
UNION ALL
SELECT c.src_entity_id, c.dst_entity_id FROM entity_relationship_candidate c
WHERE c.relationship_type = 'HAS_SELECTOR' AND c.dst_entity_id = ANY(:phones)
"""
_KIND_SIGHTINGS_SQL = f"""
SELECT x.kind, x.id, {_BEFORE} AS before
FROM (
    SELECT 'edge' AS kind, r.id, r.dst_entity_id FROM entity_relationship r
    JOIN entity p ON p.id = r.src_entity_id AND p.entity_type = 'PERSON'
    WHERE r.relationship_type = 'HAS_SELECTOR' AND r.source <> 'MANUAL' AND NOT r.attributes ? 'phone_kind'
      AND (r.dataset_id = :ds OR :ds = ANY(r.dataset_ids))
    UNION ALL
    SELECT 'suggestion', c.id, c.dst_entity_id FROM entity_relationship_candidate c
    JOIN entity p ON p.id = c.src_entity_id AND p.entity_type = 'PERSON'
    WHERE c.dataset_id = :ds AND c.relationship_type = 'HAS_SELECTOR' AND c.status = 'PENDING'
      AND NOT coalesce(c.attributes, '{{}}'::jsonb) ? 'phone_kind'
) x
JOIN mention m ON m.entity_id = x.dst_entity_id AND m.selector_type = 'PHONE'
  AND m.mentioned_type = 'EXTRACTED_TEXT' AND m.start_offset IS NOT NULL
JOIN extracted_text t ON t.id = m.mentioned_id
"""


@dataclass
class _Listing:
    """One person/phone pair seen in mail addressed to the person."""

    kinds: Counter = field(default_factory=Counter)
    senders: set[str] = field(default_factory=set)
    dates: list[datetime] = field(default_factory=list)
    mention_ids: list[str] = field(default_factory=list)


def _name_before(names: list, start: int):
    """The person name written last before `start`, within `NAME_WINDOW` (a form lists the name, then the details).

    A number before the name (`… Phone: 555-0100 | Dear Greg`) is the sender's letterhead, never the reader's.
    """
    before = [name for name in names if 0 <= start - name.end_offset <= NAME_WINDOW]
    return max(before, key=lambda name: name.end_offset, default=None)


def _names_person(name, person_id: str, display_name: str) -> bool:
    """Whether a name mention is this person: resolved to them, or a first name / nickname / surname that fits."""
    if name.entity_id == person_id:
        return True
    return " " not in name.surface_text.strip() and short_name_refers_to(name.surface_text, display_name)


def agreed_kind(kinds: Counter) -> PhoneKind | None:
    """The kind at least two in three labelled sightings agree on."""
    if not kinds:
        return None
    kind, n = kinds.most_common(1)[0]
    return PhoneKind(kind) if n * 3 >= sum(kinds.values()) * 2 else None


async def link_addressed_phones(session: AsyncSession, dataset_id: str) -> dict[str, int]:
    """Phones listed next to a person's name in mail sent to them: linked (2+ senders) or suggested."""
    params = {"ds": dataset_id}
    recipients: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for row in (await session.execute(text(_RECIPIENTS_SQL), params)).all():
        recipients[row.file_id].append((row.person_id, row.display_name))
    files = list(recipients)
    if not files:
        return {"addressed_phones_linked": 0, "addressed_phone_suggestions": 0}
    senders: dict[str, set[str]] = defaultdict(set)
    for row in (await session.execute(text(_SENDERS_SQL), {**params, "files": files})).all():
        senders[row.file_id].add(row.domain)
    phones = [
        p
        for p in (await session.execute(text(_PHONES_SQL), {**params, "files": files})).all()
        if is_phone_label(p.before)
    ]
    names: dict[str, list] = defaultdict(list)
    if phones:
        texts = list({p.text_id for p in phones})
        for row in (await session.execute(text(_NAMES_SQL), {**params, "texts": texts})).all():
            names[row.text_id].append(row)

    listings: dict[tuple[str, str], _Listing] = defaultdict(_Listing)
    for phone in phones:
        kind = phone_label_kind(phone.before)
        name = _name_before(names[phone.text_id], phone.start_offset)
        if name is None or kind is PhoneKind.FAX:  # a fax in a company's mail is the company's
            continue
        owners = {pid for pid, display in recipients[phone.file_id] if _names_person(name, pid, display)}
        if len(owners) != 1:
            continue
        listing = listings[(owners.pop(), phone.phone_id)]
        if kind:
            listing.kinds[kind.value] += 1
        listing.senders |= senders[phone.file_id]
        listing.dates += [phone.date_sent] if phone.date_sent else []
        listing.mention_ids.append(phone.id)

    decided: dict[str, set[str]] = defaultdict(set)
    phone_ids = list({phone_id for _, phone_id in listings})
    for row in (await session.execute(text(_DECIDED_SQL), {"phones": phone_ids})).all():
        decided[row.dst_entity_id].add(row.src_entity_id)

    counts: Counter = Counter()
    for (person_id, phone_id), listing in listings.items():
        if decided[phone_id]:  # someone has it already, or this pair was decided before
            continue
        linked = len(listing.senders) >= SENDERS_TO_LINK
        kind = agreed_kind(listing.kinds)
        attributes = {"phone_kind": kind.value} if kind else {}
        first, last = (min(listing.dates), max(listing.dates)) if listing.dates else (None, None)
        await session.execute(
            pg_insert(EntityRelationshipCandidateTable)
            .values(
                dataset_id=dataset_id,
                src_entity_id=person_id,
                dst_entity_id=phone_id,
                relationship_type=RelationshipType.HAS_SELECTOR,
                confidence=0.9 if linked else 0.7,
                method=RelationshipCandidateMethod.ADDRESSED_TO,
                status=ReviewStatus.CONFIRMED if linked else ReviewStatus.PENDING,
                evidence_mention_id=listing.mention_ids[0],
                attributes=attributes,
                explanation={
                    "reason": f"listed next to their name in mail sent to them by {len(listing.senders)} sender"
                    + ("s" if len(listing.senders) != 1 else ""),
                    "senders": len(listing.senders),
                    "mentions": len(listing.mention_ids),
                    "date_first": first.isoformat() if first else None,
                    "date_last": last.isoformat() if last else None,
                },
            )
            .on_conflict_do_nothing(constraint="uq_entity_relationship_candidate_triple")
        )
        if linked:
            await session.execute(
                pg_insert(EntityRelationshipTable)
                .values(
                    dataset_id=dataset_id,
                    src_entity_id=person_id,
                    dst_entity_id=phone_id,
                    relationship_type=RelationshipType.HAS_SELECTOR,
                    directed=True,
                    source=RelationshipSource.EXTRACTION,
                    attributes=attributes,
                    date_observed_start=first,
                    date_observed_end=last,
                )
                .on_conflict_do_nothing(constraint="uq_entity_relationship_triple")
            )
        counts["addressed_phones_linked" if linked else "addressed_phone_suggestions"] += 1
    await session.commit()
    logger.info(f"Phones addressed to people: {dict(counts)}")
    return {
        "addressed_phones_linked": counts["addressed_phones_linked"],
        "addressed_phone_suggestions": counts["addressed_phone_suggestions"],
    }


async def label_phone_kinds(session: AsyncSession, dataset_id: str) -> int:
    """Set `phone_kind` on people's phones (edges and pending suggestions) from how the data labels them."""
    kinds: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for row in (await session.execute(text(_KIND_SIGHTINGS_SQL), {"ds": dataset_id})).all():
        kinds[(row.kind, row.id)]  # every item, labelled or not
        if kind := phone_label_kind(row.before):
            kinds[(row.kind, row.id)][kind.value] += 1
    labelled = 0
    for (item, item_id), counted in kinds.items():
        if kind := agreed_kind(counted):
            table = "entity_relationship" if item == "edge" else "entity_relationship_candidate"
            await session.execute(
                text(
                    f"UPDATE {table} SET attributes = coalesce(attributes, '{{}}'::jsonb) || CAST(:kind AS jsonb) WHERE id = :id"
                ),
                {"kind": f'{{"phone_kind": "{kind.value}"}}', "id": item_id},
            )
            labelled += 1
    await session.commit()
    return labelled
