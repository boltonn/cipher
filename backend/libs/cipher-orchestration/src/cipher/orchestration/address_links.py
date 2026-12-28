"""Street addresses become places, and people get their home address.

Runs in `resolve-entities`' links step, after identity documents meet their holders:

1. **Address places.** Each address mention (`location` / `address`) that parses (`cipher.places.address`)
   resolves to one address location of the dataset: readings of one address (`12 Quillfield Rd`,
   `12 QUILLFIELD RO THISTLEBURY, DE`) share it (`same_address`). An address location has no coordinates.
2. **Addresses on identity documents** are the holder's: a `lives_at` edge, dated by the document's issue
   date (they lived there then). An analyst can set when they moved in and out on the edge.
3. **Addresses printed under a name** (a letter's address block, an envelope) are suggested: a `lives_at`
   suggestion when a person's name is followed by an address with only a line break between them.

Two people at one address is evidence in resolution (`shared_address`).
"""

from collections import Counter, defaultdict
from datetime import UTC, datetime, time

from loguru import logger
from sqlalchemy import text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories import PostgresEntityRepository, PostgresGraphRepository
from cipher.datastores.postgres.tables.entity_relationship_candidate import EntityRelationshipCandidateTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.utils import row_batches
from cipher.places.address import ParsedAddress, parse_address, same_address
from cipher.schemas.graph.entity import EntityCreate
from cipher.schemas.graph.entity_relationship import EntityRelationshipCreate, RelationshipCandidateMethod
from cipher.schemas.graph.location import LocationCreate
from cipher.schemas.graph.ontology import EntitySource, EntityType, LocationSource, RelationshipType

ADDRESS_BLOCK_GAP = 80  # characters between a name and the address printed under it

_ADDRESS_PLACES_SQL = """
SELECT l.id, l.attributes->'address' AS address FROM location l
WHERE l.dataset_ids @> ARRAY[CAST(:ds AS text)] AND l.source = 'ADDRESS'
"""
_ADDRESS_MENTIONS_SQL = """
SELECT id, surface_text FROM mention
WHERE dataset_ids @> ARRAY[CAST(:ds AS text)] AND entity_type = 'LOCATION' AND entity_attribute = 'address' AND entity_id IS NULL
"""
_DOCUMENT_ADDRESSES_SQL = """
SELECT d.id, d.person_id, d.details->>'address' AS address, d.date_of_issue FROM identity_document d
WHERE d.dataset_ids @> ARRAY[CAST(:ds AS text)] AND d.person_id IS NOT NULL AND d.date_rejected IS NULL AND NOT d.is_specimen
  AND d.details ? 'address'
"""
_ADDRESS_BLOCKS_SQL = rf"""
SELECT n.entity_id AS person_id, a.entity_id AS address_id, min(a.id) AS mention_id,
       count(DISTINCT a.mentioned_id) AS texts,
       min(sent.date_first) AS date_first, max(sent.date_last) AS date_last
FROM mention a
JOIN mention n ON n.mentioned_id = a.mentioned_id AND n.mentioned_type = 'EXTRACTED_TEXT'
  AND n.entity_type = 'PERSON' AND n.entity_attribute = 'name' AND n.entity_id IS NOT NULL
  AND a.start_offset - n.end_offset BETWEEN 1 AND {ADDRESS_BLOCK_GAP}
JOIN entity p ON p.id = n.entity_id AND p.entity_type = 'PERSON'
JOIN extracted_text t ON t.id = a.mentioned_id
CROSS JOIN LATERAL (SELECT substr(t.content, n.end_offset + 1, a.start_offset - n.end_offset) AS gap) g
-- when the text was sent: its copies' dates in this dataset
LEFT JOIN LATERAL (
    SELECT min(d.date_sent) AS date_first, max(d.date_sent) AS date_last
    FROM file f, LATERAL (
        SELECT CASE WHEN f.metadata->>'date_sent' ~ '^\d{{4}}-\d{{2}}-\d{{2}}' THEN (f.metadata->>'date_sent')::timestamptz END
    ) d(date_sent)
    WHERE f.text_id = a.mentioned_id AND f.dataset_id = :ds
) sent ON true
WHERE a.dataset_ids @> ARRAY[CAST(:ds AS text)] AND a.mentioned_type = 'EXTRACTED_TEXT'
  AND a.entity_type = 'LOCATION' AND a.entity_attribute = 'address' AND a.entity_id IS NOT NULL
  AND g.gap ~ '^[[:space:],.:>|*-]*$' AND position(chr(10) IN g.gap) > 0
  AND NOT EXISTS (
      SELECT 1 FROM entity_relationship r
      WHERE r.src_entity_id = n.entity_id AND r.dst_entity_id = a.entity_id AND r.relationship_type = 'LIVES_AT'
  )
GROUP BY n.entity_id, a.entity_id
"""


class AddressPlaces:
    """The dataset's address locations, found again by any reading of the address."""

    def __init__(self, session: AsyncSession, dataset_id: str):
        self.session, self.dataset_id = session, dataset_id
        self.by_house: dict[str, list[tuple[str, ParsedAddress]]] = defaultdict(list)
        self.created = 0

    async def load(self) -> "AddressPlaces":
        """Read the address places the dataset already has."""
        for location_id, address in await self.session.execute(text(_ADDRESS_PLACES_SQL), {"ds": self.dataset_id}):
            if address:
                parsed = ParsedAddress.model_validate(address)
                self.by_house[parsed.house_number].append((location_id, parsed))
        return self

    async def entity_id(self, parsed: ParsedAddress) -> str:
        """The address location's entity (same id), created on first sight."""
        for location_id, known in self.by_house[parsed.house_number]:
            if same_address(known, parsed):
                return location_id
        entity = await PostgresEntityRepository(session=self.session).create_entity(
            EntityCreate(
                dataset_ids=[self.dataset_id],
                entity_type=EntityType.LOCATION,
                display_name=parsed.label,
                source=EntitySource.EXTRACTION,
            ),
            detail=LocationCreate(
                dataset_ids=[self.dataset_id],
                source=LocationSource.ADDRESS,
                name=parsed.label,
                category="address",
                address=parsed.street_line,
                city=parsed.city,
                admin_area=parsed.state,
                country=parsed.country,
                attributes={"address": parsed.model_dump()},
            ),
        )
        self.by_house[parsed.house_number].append((entity.id, parsed))
        self.created += 1
        return entity.id


async def link_addresses(session: AsyncSession, dataset_id: str) -> dict[str, int]:
    """Address mentions to address places; document holders `lives_at` theirs; address blocks suggested."""
    places = await AddressPlaces(session, dataset_id).load()
    counts: Counter = Counter()

    attach = []
    for mention_id, surface in (await session.execute(text(_ADDRESS_MENTIONS_SQL), {"ds": dataset_id})).all():
        if parsed := parse_address(surface):
            attach.append({"id": mention_id, "entity_id": await places.entity_id(parsed)})
    for start in range(0, len(attach), 5_000):
        await session.execute(update(MentionTable), attach[start : start + 5_000])
    await session.commit()
    counts["address_mentions_attached"] = len(attach)

    graph = PostgresGraphRepository(session=session)
    for document_id, person_id, address, issued in (
        await session.execute(text(_DOCUMENT_ADDRESSES_SQL), {"ds": dataset_id})
    ).all():
        lived = datetime.combine(issued, time(), tzinfo=UTC) if issued else None  # living there when it was issued
        if parsed := parse_address(address):
            await graph.upsert_relationship(
                EntityRelationshipCreate(
                    dataset_ids=[dataset_id],
                    src_entity_id=person_id,
                    dst_entity_id=await places.entity_id(parsed),
                    relationship_type=RelationshipType.LIVES_AT,
                    directed=True,
                    attributes={"identity_document_id": document_id},
                    date_observed_start=lived,
                    date_observed_end=lived,
                )
            )
            counts["document_addresses_linked"] += 1
    await session.commit()

    blocks = (await session.execute(text(_ADDRESS_BLOCKS_SQL), {"ds": dataset_id})).all()
    if blocks:
        values = [
            {
                "dataset_id": dataset_id,
                "src_entity_id": block.person_id,
                "dst_entity_id": block.address_id,
                "relationship_type": RelationshipType.LIVES_AT,
                "confidence": 0.85 if block.texts > 1 else 0.7,
                "method": RelationshipCandidateMethod.ADDRESS_BLOCK,
                "evidence_mention_id": block.mention_id,
                "attributes": {},
                "explanation": {
                    "texts": block.texts,
                    "date_first": block.date_first.isoformat() if block.date_first else None,
                    "date_last": block.date_last.isoformat() if block.date_last else None,
                    "reason": "address printed under the name"
                    + (f" in {block.texts} texts" if block.texts > 1 else ""),
                },
            }
            for block in blocks
        ]
        for batch in row_batches(EntityRelationshipCandidateTable, values):
            await session.execute(
                pg_insert(EntityRelationshipCandidateTable)
                .values(batch)
                .on_conflict_do_nothing(constraint="uq_entity_relationship_candidate_triple")
            )
        await session.commit()
    counts["address_block_suggestions"] = len(blocks)
    counts["address_places_created"] = places.created
    logger.info(f"Addresses: {dict(counts)}")
    return dict(counts)
