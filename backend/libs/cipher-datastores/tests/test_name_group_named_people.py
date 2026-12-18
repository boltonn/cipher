"""A surname's files group by the one full name each names; files naming two stay per file (dev Postgres, rolled back)."""

from datetime import UTC, datetime
from uuid import uuid4

from cipher.datastores.postgres.repositories.mention import PostgresMentionRepository
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.testing import rolled_back_session
from cipher.schemas.graph.ontology import EntityType


async def test_files_naming_one_full_name_group_by_person_and_the_rest_are_unclaimed():
    async with rolled_back_session() as session:
        now = datetime.now(UTC)
        dataset_id = str(uuid4())
        session.add(
            DatasetTable(id=dataset_id, name=f"named-people-test-{dataset_id}", date_created=now, date_last_updated=now)
        )
        greg, zoe = str(uuid4()), str(uuid4())
        for entity_id, name in ((greg, "Greg Wexley"), (zoe, "Zoe Wexley")):
            session.add(
                EntityTable(
                    id=entity_id, entity_type=EntityType.PERSON, display_name=name, display_name_normalized=name.lower()
                )
            )
        await session.flush()

        def mention(file_id: str, surface: str, entity_id: str | None) -> None:
            session.add(
                MentionTable(
                    id=str(uuid4()),
                    dataset_ids=[dataset_id],
                    mentioned_type="STRUCTURED_FIELD",
                    mentioned_id=file_id,
                    file_id=file_id,
                    surface_text=surface,
                    normalized_value=surface.lower(),
                    entity_type=EntityType.PERSON,
                    entity_attribute="name",
                    entity_id=entity_id,
                )
            )

        # files 0-1 name Greg in full, file 2 names Greg and Zoe, file 3 names nobody
        files = [str(uuid4()) for _ in range(4)]
        for number, file_id in enumerate(files):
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
            mention(file_id, "Wexley", None)
        for file_id in files[:3]:
            mention(file_id, "Greg Wexley", greg)
        mention(files[2], "Zoe Wexley", zoe)
        await session.flush()

        repo = PostgresMentionRepository(session=session)
        people = await repo.name_group_named_people(dataset_id=dataset_id, normalized_value="wexley")
        assert [(p.entity_id, sorted(p.file_ids)) for p in people] == [(greg, sorted(files[:2]))]

        unclaimed = await repo.name_group_files(dataset_id=dataset_id, normalized_value="wexley", unclaimed=True)
        assert unclaimed.total == 2
        assert {f.file_id for f in unclaimed.data} == {files[2], files[3]}
        everything = await repo.name_group_files(dataset_id=dataset_id, normalized_value="wexley")
        assert everything.total == 4
        gregs = await repo.name_group_files(dataset_id=dataset_id, normalized_value="wexley", named_entity_id=greg)
        assert {f.file_id for f in gregs.data} == set(files[:2])  # file 3 also names Zoe: not his alone
