"""A model-read birth date that is a checked MRZ date the other way round takes the MRZ order (dev Postgres, rolled back)."""

from datetime import UTC, date, datetime
from uuid import uuid4

from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.identity_document import IdentityDocumentTable
from cipher.datastores.postgres.testing import rolled_back_session
from cipher.orchestration.identity_document_links import swap_transposed_birth_dates
from cipher.schemas.graph.ontology import EntityType


def _born(value: date, source: str) -> dict:
    checked = source == "mrz"
    return {"date_of_birth": {"value": value.isoformat(), "source": source, "checks": [], "is_valid": checked or None}}


async def test_a_swapped_licence_date_takes_the_passports_checked_order_and_other_dates_stay():
    async with rolled_back_session() as session:
        now = datetime.now(UTC)
        dataset_id = str(uuid4())
        session.add(
            DatasetTable(id=dataset_id, name=f"swap-test-{dataset_id}", date_created=now, date_last_updated=now)
        )
        people = {key: str(uuid4()) for key in ("swapped", "different", "unchecked")}
        for key, person_id in people.items():
            session.add(EntityTable(id=person_id, entity_type=EntityType.PERSON, display_name=f"Wexley {key}"))
        await session.flush()
        documents: dict[str, str] = {}

        def document(key: str, person: str, kind: str, born: date, source: str) -> None:
            documents[key] = str(uuid4())
            session.add(
                IdentityDocumentTable(
                    id=documents[key],
                    dataset_ids=[dataset_id],
                    sha256=uuid4().hex * 2,
                    document_type=kind,
                    date_of_birth=born,
                    person_id=people[person],
                    fields=_born(born, source),
                )
            )

        document("passport", "swapped", "PASSPORT", date(1961, 9, 3), "mrz")
        document("licence", "swapped", "DRIVING_LICENCE", date(1961, 3, 9), "llm")
        document("passport_2", "different", "PASSPORT", date(1970, 4, 5), "mrz")
        document("licence_2", "different", "DRIVING_LICENCE", date(1970, 6, 7), "llm")
        document("licence_3", "unchecked", "DRIVING_LICENCE", date(1980, 2, 1), "llm")
        document("id_card_3", "unchecked", "IDENTITY_CARD", date(1980, 1, 2), "llm")
        await session.flush()

        assert await swap_transposed_birth_dates(session, dataset_id) == 1
        licence = await session.get(IdentityDocumentTable, documents["licence"])
        await session.refresh(licence)
        assert licence.date_of_birth == date(1961, 9, 3)
        assert licence.fields["date_of_birth"]["other_value"] == "1961-03-09"
        for key, born in (("licence_2", date(1970, 6, 7)), ("licence_3", date(1980, 2, 1))):
            assert (await session.get(IdentityDocumentTable, documents[key])).date_of_birth == born
