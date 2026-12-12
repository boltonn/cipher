"""After names resolve: attribute claims reach people, birth-date twins merge, documents meet their holders.

Runs in `resolve-entities`' links step (`resolution._links`), after selector links:

1. **Record attributes follow their name.** A structured record (an identity document, a contact card, a
   table row) asserts attributes next to a name: date of birth, nationality, sex, place of birth. Once
   the record's name resolves, its attribute mentions take that entity. Mentions are the claims; nothing
   is copied.
2. **Agreeing claims fill the person.** `person.date_of_birth` / `person.sex` are filled when every claim
   resolved to the person agrees and the column is empty. Disagreeing claims fill nothing: the entity
   page shows each value with its files (docs/proposals/knowledge-model.md §2).
3. **Birth-date twins merge.** Auto-created people with the same full date of birth whose names agree
   (`Thomas Gregory Wexley` on a passport, `Thomas G Wexley` on a licence, or `Gregory Wexley` with
   the first given name dropped) are one person, like people sharing a personal address
   (`address_twins`). Every person belonging to the dataset (`dataset_ids`) takes part, so a verified
   person found in another dataset is merged into; any of its aliases may agree.
4. **Documents meet their holders.** Each identity document records the person its name resolved to;
   the document's other name forms (native script, MRZ spelling) become aliases, and the largest
   unassigned face on the image becomes the person's portrait.
"""

from collections import defaultdict
from datetime import date

from loguru import logger
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories._merge import fold_entity
from cipher.datastores.postgres.repositories.entity_name_key import refresh_entity_name_keys
from cipher.datastores.postgres.repositories.face import PostgresFaceRepository
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.face import FaceTable
from cipher.datastores.postgres.tables.identity_document import IdentityDocumentTable
from cipher.datastores.postgres.tables.person import PersonTable
from cipher.datastores.postgres.utils import normalize_name
from cipher.names import fold, parse_name
from cipher.orchestration.address_twins import same_person
from cipher.orchestration.identity_document_records import EXTRACTOR, name_forms
from cipher.schemas._base.common import Sex
from cipher.schemas._base.exceptions import MergeConflictError
from cipher.schemas.graph.ontology import ONTOLOGY, EntityType
from cipher.schemas.identity.face import FaceAssignment, FaceAssignmentMethod
from cipher.schemas.identity.identity_document import IdentityDocument

_PERSON_ATTRIBUTES = sorted(ONTOLOGY[EntityType.PERSON].mention_attributes - {"name"})

_ATTACH_RECORD_ATTRIBUTES = """
UPDATE mention am SET entity_id = nm.entity_id
FROM mention nm
JOIN entity e ON e.id = nm.entity_id AND e.entity_type = 'PERSON'
WHERE nm.dataset_id = :dataset_id AND am.dataset_id = :dataset_id
  AND nm.mentioned_type = 'STRUCTURED_FIELD' AND am.mentioned_type = 'STRUCTURED_FIELD'
  AND nm.entity_attribute = 'name' AND nm.entity_id IS NOT NULL
  AND am.mentioned_id = nm.mentioned_id AND am.field_path = nm.field_path
  AND am.file_id IS NOT DISTINCT FROM nm.file_id
  AND am.entity_type = 'PERSON' AND am.entity_attribute = ANY(:attributes)
  AND am.entity_id IS DISTINCT FROM nm.entity_id
"""

_PERSON_CLAIMS = """
SELECT m.entity_id, m.entity_attribute, array_agg(DISTINCT m.normalized_value) AS claimed
FROM mention m JOIN entity e ON e.id = m.entity_id AND e.entity_type = 'PERSON'
WHERE m.dataset_id = :dataset_id AND m.entity_attribute IN ('date_of_birth', 'sex')
  AND m.normalized_value IS NOT NULL
GROUP BY m.entity_id, m.entity_attribute
"""

_TWINS = """
SELECT e.id, e.display_name, e.aliases, e.is_verified, e.is_provisional, p.date_of_birth, p.sex,
       (SELECT count(*) FROM mention m WHERE m.entity_id = e.id) AS mentions
FROM entity e JOIN person p ON p.id = e.person_id
WHERE e.dataset_ids @> ARRAY[CAST(:dataset_id AS text)] AND e.entity_type = 'PERSON'
  AND p.date_of_birth IS NOT NULL
"""


async def attach_record_attributes(session: AsyncSession, dataset_id: str) -> int:
    """Attribute mentions in a structured record take the entity its name resolved to. Returns mentions moved."""
    result = await session.execute(
        text(_ATTACH_RECORD_ATTRIBUTES), {"dataset_id": dataset_id, "attributes": _PERSON_ATTRIBUTES}
    )
    await session.commit()
    return result.rowcount or 0


def _as_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value) if len(value) == 10 else None
    except ValueError:
        return None


async def fill_person_attributes(session: AsyncSession, dataset_id: str) -> int:
    """Fill an empty date of birth / sex when every claim on the person agrees. Returns people changed."""
    claims: dict[str, dict[str, list[str]]] = defaultdict(dict)
    for entity_id, attribute, claimed in await session.execute(text(_PERSON_CLAIMS), {"dataset_id": dataset_id}):
        claims[entity_id][attribute] = claimed
    changed = 0
    for entity_id, by_attribute in claims.items():
        person = await session.get(PersonTable, entity_id)
        if person is None:
            continue
        dates = by_attribute.get("date_of_birth", [])
        sexes = by_attribute.get("sex", [])
        before = (person.date_of_birth, person.sex)
        if person.date_of_birth is None and len(dates) == 1 and (value := _as_date(dates[0])):
            person.date_of_birth = value
        if person.sex is None and len(sexes) == 1 and sexes[0] in {s.value for s in Sex}:
            person.sex = Sex(sexes[0])
        changed += (person.date_of_birth, person.sex) != before
    await session.commit()
    return changed


def _forenames(name: str) -> tuple[str | None, list[str]]:
    parsed = parse_name(name)
    surname = fold(parsed.primary_surname) if parsed.primary_surname else None
    return surname, [fold(word) for word in (*parsed.given, *parsed.middle)]


def _drops_given_names(a: str, b: str) -> bool:
    """One name is the other with given names left out, in order (`Gregory A Wexley` ~ `Thomas Gregory Alan Wexley`).

    A word matches a whole word, or the start of one when it is an initial or 3+ letters.
    """
    (surname_a, words_a), (surname_b, words_b) = _forenames(a), _forenames(b)
    if not surname_a or surname_a != surname_b or not words_a or not words_b or len(words_a) == len(words_b):
        return False
    short, long = sorted((words_a, words_b), key=len)
    remaining = iter(long)
    return all(
        any(word == other or (len(word) != 2 and other.startswith(word)) for other in remaining) for word in short
    )


def _names_agree(name: str, keeper_names: list[str], *, surname_words: frozenset[str]) -> bool:
    return any(
        same_person(name, other, surname_words=surname_words) or _drops_given_names(name, other)
        for other in keeper_names
    )


async def merge_birth_date_twins(session: AsyncSession, dataset_id: str) -> int:
    """Fold auto-created people into one with the same full date of birth and an agreeing name. Returns merged."""
    by_date: dict[date, list] = defaultdict(list)
    for row in await session.execute(text(_TWINS), {"dataset_id": dataset_id}):
        by_date[row.date_of_birth].append(row)
    merged = 0
    for rows in by_date.values():
        if len(rows) < 2:
            continue
        surnames = frozenset(
            fold(parsed.primary_surname) for r in rows if (parsed := parse_name(r.display_name)).primary_surname
        )
        keeper = min(rows, key=lambda r: (not r.is_verified, r.is_provisional, -r.mentions, r.display_name, r.id))
        for row in rows:
            if row is keeper or row.is_verified or not row.is_provisional:
                continue
            if row.sex and keeper.sex and row.sex != keeper.sex:
                continue
            if not _names_agree(
                row.display_name, [keeper.display_name, *(keeper.aliases or [])], surname_words=surnames
            ):
                continue
            try:
                await fold_entity(session, source_id=row.id, target_id=keeper.id)
                await session.commit()
            except MergeConflictError:
                logger.info(f"Birth-date twins {row.id} / {keeper.id} disagree on a one-value field; left apart")
                await session.rollback()
                continue
            merged += 1
    return merged


async def _add_aliases(session: AsyncSession, person_id: str, forms: list[str]) -> None:
    person = await session.get(EntityTable, person_id)
    known = {normalize_name(n) for n in [person.display_name, *(person.aliases or [])]}
    new = [form for form in forms if normalize_name(form) not in known]
    if new:
        aliases = [*(person.aliases or []), *new]
        await session.execute(update(EntityTable).where(EntityTable.id == person_id).values(aliases=aliases))
        await refresh_entity_name_keys(
            session,
            entity_id=person_id,
            entity_type=EntityType.PERSON,
            display_name=person.display_name,
            aliases=aliases,
        )


async def _portrait(session: AsyncSession, document: IdentityDocumentTable, person_id: str) -> str | None:
    """The largest unrejected face on the image; linked to the person unless it already belongs to someone."""
    faces = (
        (
            await session.execute(
                select(FaceTable).where(FaceTable.image_id == document.sha256, FaceTable.date_rejected.is_(None))
            )
        )
        .scalars()
        .all()
    )
    if not faces:
        return None
    face = max(faces, key=lambda f: f.bounding_box.get("width", 0) * f.bounding_box.get("height", 0))
    if face.person_id is None:
        repository = PostgresFaceRepository(session)
        await repository.assign_person(
            face.id,
            FaceAssignment(
                person_id=person_id, assignment_method=FaceAssignmentMethod.AUTOMATIC, assignment_confidence=1.0
            ),
        )
        if not await repository.get_representative_faces(person_id):
            await repository.set_primary_representative(face.id)
    elif face.person_id != person_id:
        logger.info(f"Portrait on document {document.id} belongs to another person; shown as a conflict")
    return face.id


async def link_identity_documents(session: AsyncSession, dataset_id: str) -> int:
    """Each document gets the person its name resolved to, that person its aliases and portrait. Returns linked."""
    rows = await session.execute(
        text(
            """SELECT d.id, m.entity_id FROM identity_document d
               JOIN mention m ON m.mentioned_id = d.id AND m.extractor = :extractor AND m.entity_attribute = 'name'
               JOIN entity e ON e.id = m.entity_id AND e.entity_type = 'PERSON'
               WHERE d.dataset_id = :dataset_id AND d.date_rejected IS NULL"""
        ),
        {"dataset_id": dataset_id, "extractor": EXTRACTOR},
    )
    linked = 0
    for document_id, person_id in rows.all():
        row = await session.get(IdentityDocumentTable, document_id)
        document = IdentityDocument.model_validate(row, from_attributes=True)
        await _add_aliases(session, person_id, name_forms(document))
        face_id = await _portrait(session, row, person_id) if row.page_number == 1 else row.face_id
        if (row.person_id, row.face_id) != (person_id, face_id):
            row.person_id, row.face_id = person_id, face_id
            linked += 1
    await session.commit()
    return linked
