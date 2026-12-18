"""A Resolve decision replans only the addresses its entity appears with, same answer as the full sweep (dev Postgres, rolled back)."""

from datetime import UTC, datetime
from uuid import uuid4

from cipher.datastores.postgres.repositories.graph import PostgresGraphRepository
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.testing import rolled_back_session
from cipher.schemas.graph.entity_relationship import RelationshipSource
from cipher.schemas.graph.ontology import EntityType, RelationshipType


async def test_scoped_replan_matches_the_full_sweep_for_the_entitys_addresses():
    async with rolled_back_session() as session:
        now = datetime.now(UTC)
        dataset_id = str(uuid4())
        session.add(
            DatasetTable(id=dataset_id, name=f"scoped-links-test-{dataset_id}", date_created=now, date_last_updated=now)
        )
        thomas, dana = str(uuid4()), str(uuid4())
        thomas_address, dana_address = str(uuid4()), str(uuid4())
        session.add(EntityTable(id=thomas, entity_type=EntityType.PERSON, display_name="Thomas Wexley"))
        session.add(EntityTable(id=dana, entity_type=EntityType.PERSON, display_name="Dana Quillfield"))
        session.add(EntityTable(id=thomas_address, entity_type=EntityType.SELECTOR, display_name="twexley@example.com"))
        session.add(
            EntityTable(id=dana_address, entity_type=EntityType.SELECTOR, display_name="dquillfield@example.org")
        )
        await session.flush()

        def header(file_id: str, slot: str, name: str, actor: str, address_id: str, address: str) -> None:
            common = {
                "dataset_ids": [dataset_id],
                "mentioned_type": "STRUCTURED_FIELD",
                "mentioned_id": file_id,
                "file_id": file_id,
                "field_path": slot,
            }
            session.add(
                MentionTable(id=str(uuid4()), surface_text=name, entity_attribute="name", entity_id=actor, **common)
            )
            session.add(
                MentionTable(
                    id=str(uuid4()),
                    surface_text=address,
                    entity_type=EntityType.SELECTOR,
                    selector_type="EMAIL",
                    normalized_value=address,
                    entity_id=address_id,
                    **common,
                )
            )

        for number in range(3):
            file_id = str(uuid4())
            session.add(
                FileTable(
                    id=file_id,
                    date_loaded=now,
                    dataset_id=dataset_id,
                    filename=f"mail-{number}.eml",
                    filetype_group="EMAIL",
                    filetype="eml",
                    md5=uuid4().hex,
                    mime_type="message/rfc822",
                    path=f"/mail-{number}.eml",
                    sha256=uuid4().hex * 2,
                    size=1,
                    uri=f"file:///mail-{number}.eml",
                )
            )
            await session.flush()
            header(file_id, "header.from", "Thomas Wexley", thomas, thomas_address, "twexley@example.com")
            header(file_id, "header.to[0]", "Dana Quillfield", dana, dana_address, "dquillfield@example.org")
        # an inferred edge the evidence no longer supports: Dana does not own Thomas's address
        session.add(
            EntityRelationshipTable(
                dataset_ids=[dataset_id],
                src_entity_id=dana,
                dst_entity_id=thomas_address,
                relationship_type=RelationshipType.HAS_SELECTOR,
                directed=True,
                source=RelationshipSource.SELECTOR_INFERENCE,
                attributes={},
            )
        )
        await session.flush()

        graph = PostgresGraphRepository(session=session)
        full_link, full_unlink = await graph.plan_header_selector_links(dataset_id)
        assert (thomas, thomas_address) in full_link
        assert full_unlink == {(dana, thomas_address)}

        scoped_link, scoped_unlink = await graph.plan_header_selector_links(dataset_id, entity_ids=[thomas])
        # only the address in Thomas's own header slots is replanned -- with all its evidence, Dana's stale edge included
        assert (dana, dana_address) in full_link
        assert scoped_link == {pair for pair in full_link if pair[1] == thomas_address}
        assert scoped_unlink == full_unlink
