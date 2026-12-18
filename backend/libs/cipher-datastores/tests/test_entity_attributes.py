"""An entity's attribute values from the data ("also seen"), on the dev Postgres, rolled back."""

from datetime import UTC, date, datetime
from uuid import uuid4

from cipher.datastores.postgres.repositories.entity import PostgresEntityRepository
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.tables.person import PersonTable
from cipher.datastores.postgres.testing import rolled_back_session
from cipher.schemas.graph.mention import MentionedType
from cipher.schemas.graph.ontology import EntityType


async def test_one_value_attribute_with_two_values_is_a_conflict():
    """Two dates of birth conflict until one is stored (most files first); two nationalities never do."""
    async with rolled_back_session() as session:
        now = datetime.now(UTC)
        dataset_id, person_id = str(uuid4()), str(uuid4())
        session.add(
            DatasetTable(
                id=dataset_id, name=f"entity-attributes-test-{dataset_id}", date_created=now, date_last_updated=now
            )
        )
        session.add(EntityTable(id=person_id, entity_type=EntityType.PERSON, display_name="Thomas Gregory Wexley"))
        await session.flush()
        session.add(PersonTable(id=person_id, date_of_birth=date(1961, 2, 3)))
        await session.flush()
        (await session.get(EntityTable, person_id)).person_id = person_id

        claims = [
            ("date_of_birth", "1961-02-03"),
            ("date_of_birth", "1961-02-03"),
            ("date_of_birth", "1961-03-02"),
            ("nationality", "UTO"),
            ("nationality", "ZZY"),
        ]
        for number, (attribute, value) in enumerate(claims):
            file_id = str(uuid4())
            session.add(
                FileTable(
                    id=file_id,
                    dataset_id=dataset_id,
                    filename=f"card-{number}.jpg",
                    filetype_group="image",
                    filetype="jpeg",
                    md5=uuid4().hex,
                    mime_type="image/jpeg",
                    path=f"/cards/card-{number}.jpg",
                    sha256=uuid4().hex * 2,
                    size=1,
                    uri=f"file:///cards/card-{number}.jpg",
                )
            )
            await session.flush()
            session.add(
                MentionTable(
                    dataset_ids=[dataset_id],
                    entity_id=person_id,
                    mentioned_type=MentionedType.STRUCTURED_FIELD,
                    mentioned_id=str(uuid4()),
                    file_id=file_id,
                    surface_text=value,
                    entity_type=EntityType.PERSON,
                    entity_attribute=attribute,
                    normalized_value=value,
                    extractor="iddoc",
                )
            )
        await session.flush()

        by_attribute = {
            a.attribute: a for a in await PostgresEntityRepository(session=session).attribute_values(person_id)
        }
        born = by_attribute["date_of_birth"]
        assert (born.is_one_value, born.is_conflicting, born.chosen) == (True, False, ["1961-02-03"])
        assert [(v.value, v.file_count) for v in born.values] == [("1961-02-03", 2), ("1961-03-02", 1)]
        assert born.values[0].files[0].path.startswith("/cards/")
        nationality = by_attribute["nationality"]
        assert (nationality.is_one_value, nationality.is_conflicting, len(nationality.values)) == (False, False, 2)

        (await session.get(PersonTable, person_id)).date_of_birth = None
        await session.flush()
        unsettled = await PostgresEntityRepository(session=session).attribute_values(person_id)
        assert next(a for a in unsettled if a.attribute == "date_of_birth").is_conflicting
