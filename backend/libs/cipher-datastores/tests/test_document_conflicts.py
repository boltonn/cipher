"""People whose identity documents disagree, on the dev Postgres, rolled back."""

from datetime import UTC, date, datetime
from uuid import uuid4

from cipher.datastores.postgres.repositories.identity_document import PostgresIdentityDocumentRepository
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.face import FaceTable
from cipher.datastores.postgres.tables.identity_document import IdentityDocumentTable
from cipher.datastores.postgres.tables.image import ImageTable
from cipher.datastores.postgres.tables.person import PersonTable
from cipher.datastores.postgres.testing import rolled_back_session
from cipher.schemas.graph.ontology import EntityType
from cipher.schemas.identity.face import FACE_EMBEDDING_DIMENSION
from cipher.schemas.identity.identity_document import DocumentFieldName


def _embedding(axis: int) -> list[float]:
    return [1.0 if i == axis else 0.0 for i in range(FACE_EMBEDDING_DIMENSION)]


async def test_documents_that_disagree_are_listed_same_face_first_and_agreeing_ones_are_not():
    async with rolled_back_session() as session:
        now = datetime.now(UTC)
        dataset_id = str(uuid4())
        session.add(
            DatasetTable(id=dataset_id, name=f"conflicts-test-{dataset_id}", date_created=now, date_last_updated=now)
        )
        people = {key: str(uuid4()) for key in ("same_face", "other_face", "agree", "born_elsewhere")}
        for key, person_id in people.items():
            session.add(EntityTable(id=person_id, entity_type=EntityType.PERSON, display_name=f"Wexley {key}"))
        await session.flush()

        async def document(
            person: str,
            kind: str,
            born: date,
            *,
            axis: int | None = None,
            specimen: bool = False,
            place: str | None = None,
        ):
            sha256 = uuid4().hex * 2
            face_id = None
            if axis is not None:
                session.add(ImageTable(id=sha256, width=100, height=100))
                await session.flush()
                face_id = str(uuid4())
                session.add(
                    FaceTable(
                        id=face_id,
                        image_id=sha256,
                        bounding_box={"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.2},
                        landmarks=[],
                        is_representative=False,
                        is_primary=False,
                        date_created=now,
                        embedding=_embedding(axis),
                    )
                )
                await session.flush()
            session.add(
                IdentityDocumentTable(
                    dataset_ids=[dataset_id],
                    sha256=sha256,
                    document_type=kind,
                    date_of_birth=born,
                    sex="MALE",
                    place_of_birth=place,
                    person_id=people[person],
                    face_id=face_id,
                    is_specimen=specimen,
                )
            )

        await document("same_face", "PASSPORT", date(1961, 2, 3), axis=0)
        await document("same_face", "DRIVING_LICENCE", date(1961, 3, 2), axis=0)
        await document("other_face", "PASSPORT", date(1970, 1, 1), axis=1)
        await document("other_face", "DRIVING_LICENCE", date(1972, 5, 5), axis=2)
        await document("agree", "PASSPORT", date(1980, 1, 1))
        await document("agree", "DRIVING_LICENCE", date(1980, 1, 1))
        await document("agree", "PASSPORT", date(1999, 9, 9), specimen=True)
        await document("born_elsewhere", "PASSPORT", date(1985, 4, 4), place="OHIO, U.S.A.")
        await document("born_elsewhere", "PASSPORT", date(1985, 4, 4), place="OHIO, U.S.A.")
        await document("born_elsewhere", "PASSPORT", date(1985, 4, 4), place="SPRINGFIELD, IL")
        await session.flush()

        repository = PostgresIdentityDocumentRepository(session)
        conflicts = await repository.conflicts(dataset_ids=[dataset_id])
        assert [c.person_id for c in conflicts] == [people["same_face"], people["other_face"], people["born_elsewhere"]]
        same, other, elsewhere = conflicts
        assert elsewhere.fields == [DocumentFieldName.PLACE_OF_BIRTH]
        assert same.fields == [DocumentFieldName.DATE_OF_BIRTH]
        assert (same.is_same_face, round(same.portrait_similarity, 3)) == (True, 1.0)
        assert (other.is_same_face, round(other.portrait_similarity, 3)) == (False, 0.0)
        assert len(same.documents) == 2

        session.add(PersonTable(id=people["born_elsewhere"], place_of_birth="OHIO, U.S.A."))
        await session.flush()
        settled = await repository.conflicts(dataset_ids=[dataset_id])
        assert people["born_elsewhere"] not in [c.person_id for c in settled]

        only = await repository.conflicts(dataset_ids=[dataset_id], person_id=people["other_face"])
        assert [c.person_id for c in only] == [people["other_face"]]
        assert await repository.conflicts(dataset_ids=[str(uuid4())]) == []
