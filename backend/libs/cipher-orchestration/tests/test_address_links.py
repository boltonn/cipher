"""Addresses become places and people get their home address (dev Postgres, rolled back)."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select

from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.entity_relationship_candidate import EntityRelationshipCandidateTable
from cipher.datastores.postgres.tables.extracted_text import ExtractedTextTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.identity_document import IdentityDocumentTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.testing import rolled_back_session
from cipher.orchestration.address_links import link_addresses
from cipher.schemas.graph.entity_relationship import RelationshipCandidateMethod
from cipher.schemas.graph.ontology import EntityType, RelationshipType

LETTER = "Dear sir,\n\nThomas Q Wexley\n12 Quillfield Hollow Rd\nThistlebury, DE 19998\n\nYours"


async def test_a_licence_address_and_a_letters_address_block_meet_at_one_place():
    async with rolled_back_session() as session:
        now = datetime.now(UTC)
        dataset_id = str(uuid4())
        session.add(
            DatasetTable(id=dataset_id, name=f"address-test-{dataset_id}", date_created=now, date_last_updated=now)
        )
        holder, writer = str(uuid4()), str(uuid4())
        session.add(EntityTable(id=holder, entity_type=EntityType.PERSON, display_name="THOMAS QUINCY WEXLEY"))
        session.add(EntityTable(id=writer, entity_type=EntityType.PERSON, display_name="Thomas Q Wexley"))
        sha256 = uuid4().hex * 2
        file_id, text_id = str(uuid4()), uuid4().hex * 2
        session.add(
            ExtractedTextTable(
                id=text_id,
                dataset_ids=[dataset_id],
                content=LETTER,
                content_format="text",
                extractor="test",
                date_created=now,
                date_last_updated=now,
            )
        )
        await session.flush()
        session.add(
            FileTable(
                id=file_id,
                date_loaded=now,
                dataset_id=dataset_id,
                filename="letter.txt",
                filetype_group="TEXT",
                filetype="txt",
                md5=uuid4().hex,
                mime_type="text/plain",
                path="/letter.txt",
                sha256=sha256,
                size=len(LETTER),
                uri="file:///letter.txt",
                text_id=text_id,
            )
        )
        await session.flush()

        def mention(surface: str, *, entity_type: str, attribute: str, entity_id: str | None = None) -> str:
            start = LETTER.index(surface)
            mention_id = str(uuid4())
            session.add(
                MentionTable(
                    id=mention_id,
                    dataset_ids=[dataset_id],
                    mentioned_type="EXTRACTED_TEXT",
                    mentioned_id=text_id,
                    surface_text=surface,
                    entity_type=entity_type,
                    entity_attribute=attribute,
                    entity_id=entity_id,
                    start_offset=start,
                    end_offset=start + len(surface),
                    date_created=now,
                    date_updated=now,
                )
            )
            return mention_id

        mention("Thomas Q Wexley", entity_type="PERSON", attribute="name", entity_id=writer)
        address_mention = mention(
            "12 Quillfield Hollow Rd\nThistlebury, DE 19998", entity_type="LOCATION", attribute="address"
        )
        session.add(
            IdentityDocumentTable(
                dataset_ids=[dataset_id],
                sha256=uuid4().hex * 2,
                document_type="DRIVING_LICENCE",
                person_id=holder,
                details={"address": "12 QUILLFIELD RO THISTLEBURY, DE 19948-1669"},
            )
        )
        await session.flush()

        counts = await link_addresses(session, dataset_id)
        assert counts["address_places_created"] == 1
        place = (await session.get(MentionTable, address_mention)).entity_id
        assert place is not None
        edge = (
            await session.execute(
                select(EntityRelationshipTable).where(EntityRelationshipTable.src_entity_id == holder)
            )
        ).scalar_one()
        assert (edge.dst_entity_id, edge.relationship_type) == (place, RelationshipType.LIVES_AT)
        suggestion = (
            await session.execute(
                select(EntityRelationshipCandidateTable).where(EntityRelationshipCandidateTable.src_entity_id == writer)
            )
        ).scalar_one()
        assert (suggestion.dst_entity_id, suggestion.method) == (place, RelationshipCandidateMethod.ADDRESS_BLOCK)
