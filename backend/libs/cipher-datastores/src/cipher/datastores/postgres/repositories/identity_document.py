"""Identity documents found in datasets (one row per document image). See docs/proposals/identity-documents.md.

A document is content: one row per (image, page) however many datasets hold the image, listing them in
`dataset_ids`. Pipeline writes go through `save`, which never overwrites a row an analyst corrected or rejected.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, Text, cast, func, select, text, true, update
from sqlalchemy.dialects.postgresql import ARRAY, insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.identity_document import IdentityDocumentRepository, Portrait
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.face import FaceTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.identity_document import IdentityDocumentTable
from cipher.datastores.postgres.tables.image import ImageTable
from cipher.datastores.postgres.utils import required
from cipher.schemas.identity.face import DEFAULT_FACE_SIMILARITY
from cipher.schemas.identity.identity_document import (
    CONFLICT_FIELDS,
    DocumentConflict,
    DocumentField,
    FieldSource,
    IdentityDocument,
    IdentityDocumentCorrection,
    IdentityDocumentCreate,
    IdentityDocumentListParams,
    IdentityDocumentPage,
    IdentityDocumentPublic,
    MrzCheckResult,
)


def _union(stored: Any, added: Any) -> ColumnElement[list[str]]:
    """Two dataset lists as one, without repeats."""
    combined = func.array_cat(stored, cast(added, ARRAY(Text)))
    return func.array(select(func.unnest(combined)).distinct().scalar_subquery())


def _record(row: IdentityDocumentTable) -> IdentityDocument:
    return IdentityDocument.model_validate(row, from_attributes=True)


class PostgresIdentityDocumentRepository(IdentityDocumentRepository):
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, document_id: str) -> IdentityDocument | None:
        """One document by id."""
        row = await self.session.get(IdentityDocumentTable, document_id)
        return _record(row) if row else None

    async def list_for_dataset(self, dataset_id: str) -> list[IdentityDocument]:
        """A dataset's documents, rejected ones included, oldest first."""
        rows = await self.session.scalars(
            select(IdentityDocumentTable)
            .where(IdentityDocumentTable.dataset_ids.contains([dataset_id]))
            .order_by(IdentityDocumentTable.date_created)
        )
        return [_record(row) for row in rows]

    async def list_for_image(self, sha256: str) -> list[IdentityDocument]:
        """The documents read from one image (one per page)."""
        rows = await self.session.scalars(
            select(IdentityDocumentTable)
            .where(IdentityDocumentTable.sha256 == sha256)
            .order_by(IdentityDocumentTable.page_number)
        )
        return [_record(row) for row in rows]

    async def save(self, document: IdentityDocumentCreate) -> IdentityDocument | None:
        """Insert or re-read a document image; None when an analyst corrected or rejected the stored row.

        Its `dataset_ids` join the stored row's either way.
        """
        values = document.model_dump(mode="json")
        values["date_of_birth"], values["date_of_issue"], values["date_of_expiry"] = (
            document.date_of_birth,
            document.date_of_issue,
            document.date_of_expiry,
        )
        key = ("dataset_ids", "sha256", "page_number", "person_id", "face_id")  # links are set by `link`
        statement = pg_insert(IdentityDocumentTable).values(**values)
        statement = statement.on_conflict_do_update(
            constraint="uq_identity_document_image",
            set_={
                **{name: statement.excluded[name] for name in values if name not in key},
                "dataset_ids": _union(IdentityDocumentTable.dataset_ids, statement.excluded.dataset_ids),
            },
            where=(IdentityDocumentTable.is_corrected.is_(False)) & (IdentityDocumentTable.date_rejected.is_(None)),
        ).returning(IdentityDocumentTable)
        row = (await self.session.execute(statement)).scalar_one_or_none()
        if row is None:
            await self.session.execute(
                update(IdentityDocumentTable)
                .where(
                    IdentityDocumentTable.sha256 == document.sha256,
                    IdentityDocumentTable.page_number == document.page_number,
                )
                .values(dataset_ids=_union(IdentityDocumentTable.dataset_ids, document.dataset_ids))
            )
        return _record(row) if row else None

    async def link(self, document_id: str, *, person_id: str | None, face_id: str | None) -> None:
        """Record the person the document names and the face printed on it."""
        await self.session.execute(
            update(IdentityDocumentTable)
            .where(IdentityDocumentTable.id == document_id)
            .values(person_id=person_id, face_id=face_id)
        )

    async def list_documents(self, params: IdentityDocumentListParams) -> IdentityDocumentPage:
        """Documents matching the filters with a file holding each and the person it names, newest first."""
        t = IdentityDocumentTable
        where = [t.date_rejected.is_not(None) if params.is_rejected else t.date_rejected.is_(None)]
        if params.dataset_ids is not None:
            where.append(t.dataset_ids.overlap(params.dataset_ids))
        if params.person_id:
            where.append(t.person_id == params.person_id)
        if params.sha256:
            where.append(t.sha256 == params.sha256)
        if params.document_type:
            where.append(t.document_type == params.document_type)
        total = await self.session.scalar(select(func.count()).select_from(t).where(*where))
        items = await self._public(
            where, order_by=(t.date_created.desc(), t.id), limit=params.limit, offset=params.offset
        )
        return IdentityDocumentPage(items=items, total=total or 0)

    async def _public(
        self, where: list, *, order_by: tuple, limit: int | None = None, offset: int = 0
    ) -> list[IdentityDocumentPublic]:
        """Documents with a file holding each and the name of the person each names."""
        t = IdentityDocumentTable
        a_file = (
            select(FileTable.id, FileTable.path)
            .where(FileTable.sha256 == t.sha256)
            .order_by(FileTable.path)
            .limit(1)
            .lateral()
        )
        rows = await self.session.execute(
            select(t, a_file.c.id, a_file.c.path, EntityTable.display_name)
            .select_from(t)
            .outerjoin(a_file, true())
            .outerjoin(EntityTable, EntityTable.id == t.person_id)
            .where(*where)
            .order_by(*order_by)
            .limit(limit)
            .offset(offset)
        )
        return [
            IdentityDocumentPublic(
                **_record(row).model_dump(), file_id=file_id, file_path=file_path, person_name=person_name
            )
            for row, file_id, file_path, person_name in rows
        ]

    async def conflicts(self, *, dataset_ids: list[str] | None, person_id: str | None = None) -> list[DocumentConflict]:
        """People whose documents disagree on a CONFLICT_FIELD, those whose portraits show one face first.

        Specimens and rejected documents don't count. A correction that makes the documents agree, or a value stored on
        the person (the analyst's choice), settles the field; the person drops off once every field is settled.
        """
        unsettled = [f"(count(DISTINCT d.{field}) > 1 AND bool_and(p.{field} IS NULL))" for field in CONFLICT_FIELDS]
        disagreeing = " OR ".join(unsettled)
        scope = "AND d.dataset_ids && CAST(:dataset_ids AS text[])" if dataset_ids is not None else ""
        person = "AND d.person_id = :person_id" if person_id else ""
        rows = await self.session.execute(
            text(
                f"""WITH docs AS (
                        SELECT d.* FROM identity_document d
                        WHERE d.person_id IS NOT NULL AND d.date_rejected IS NULL AND NOT d.is_specimen {scope} {person}
                    ), people AS (
                        SELECT d.person_id, {", ".join(unsettled)}
                        FROM docs d LEFT JOIN person p ON p.id = d.person_id
                        GROUP BY d.person_id HAVING {disagreeing}
                    )
                    SELECT p.*, (
                        SELECT min(1 - (fa.embedding <=> fb.embedding))
                        FROM docs a JOIN docs b ON b.person_id = a.person_id AND a.face_id < b.face_id
                        JOIN face fa ON fa.id = a.face_id JOIN face fb ON fb.id = b.face_id
                        WHERE a.person_id = p.person_id
                    ) AS similarity
                    FROM people p"""
            ),
            {"dataset_ids": dataset_ids, "person_id": person_id},
        )
        found = {row[0]: row for row in rows.tuples().all()}
        if not found:
            return []
        t = IdentityDocumentTable
        where = [t.person_id.in_(found), t.date_rejected.is_(None), t.is_specimen.is_(False)]
        if dataset_ids is not None:
            where.append(t.dataset_ids.overlap(dataset_ids))
        documents: dict[str, list[IdentityDocumentPublic]] = {}
        for document in await self._public(where, order_by=(t.document_type, t.date_created)):
            if document.person_id:
                documents.setdefault(document.person_id, []).append(document)
        conflicts = [
            DocumentConflict(
                person_id=person_id,
                person_name=documents[person_id][0].person_name,
                fields=[field for field, differs in zip(CONFLICT_FIELDS, row[1:-1], strict=True) if differs],
                documents=documents[person_id],
                portrait_similarity=row[-1],
                is_same_face=None if row[-1] is None else row[-1] >= DEFAULT_FACE_SIMILARITY,
            )
            for person_id, row in found.items()
        ]
        return sorted(
            conflicts, key=lambda c: (c.portrait_similarity is None, -(c.portrait_similarity or 0), c.person_name or "")
        )

    async def get_public(self, document_id: str) -> IdentityDocumentPublic | None:
        """One document as the review list shows it."""
        row = await self.session.get(IdentityDocumentTable, document_id)
        if row is None:
            return None
        file = (
            await self.session.execute(
                select(FileTable.id, FileTable.path)
                .where(FileTable.sha256 == row.sha256)
                .order_by(FileTable.path)
                .limit(1)
            )
        ).first()
        person = await self.session.get(EntityTable, row.person_id) if row.person_id else None
        return IdentityDocumentPublic(
            **_record(row).model_dump(),
            file_id=file.id if file else None,
            file_path=file.path if file else None,
            person_name=person.display_name if person else None,
        )

    async def portrait(self, document: IdentityDocument) -> Portrait | None:
        """Where the portrait's eyes, nose and mouth are on an image document; None for a PDF page or no portrait."""
        if document.face_id is None:
            return None
        row = (
            await self.session.execute(
                select(FaceTable.landmarks, ImageTable.width, ImageTable.height)
                .join(ImageTable, ImageTable.id == FaceTable.image_id)
                .where(FaceTable.id == document.face_id, FaceTable.image_id == document.sha256)
            )
        ).first()
        return Portrait(landmarks=row.landmarks or [], width=row.width, height=row.height) if row else None

    async def correct(self, document_id: str, correction: IdentityDocumentCorrection, *, user_id: str) -> None:
        """Apply an analyst's edits; each edited or boxed field becomes `source: user` and the row is never re-read.

        A corrected value keeps the box it was read from unless a new one is drawn.
        """
        row = required(
            await self.session.get(IdentityDocumentTable, document_id),
            entity_name="IdentityDocument",
            identifier=document_id,
        )
        fields = dict(row.fields or {})
        for name in dict.fromkeys([*correction.changed, *correction.boxes]):
            value = getattr(correction.fields, name)
            setattr(row, name, value)
            shown = value.value if hasattr(value, "value") else value
            box = correction.boxes[name] if name in correction.boxes else (fields.get(name) or {}).get("box")
            fields[name] = DocumentField(
                value=None if shown is None else str(shown), source=FieldSource.USER, box=box
            ).model_dump(mode="json")
        row.fields = fields
        row.is_corrected, row.corrected_by, row.date_corrected = True, user_id, datetime.now(UTC)

    async def apply_mrz_check(self, document_id: str, checked: MrzCheckResult, *, replace_mrz: bool) -> None:
        """Store a re-checked MRZ (`replace_mrz`) and each field's result against its check digit."""
        row = required(
            await self.session.get(IdentityDocumentTable, document_id),
            entity_name="IdentityDocument",
            identifier=document_id,
        )
        if replace_mrz:
            row.mrz, row.is_mrz_valid, row.is_name_truncated = (
                checked.mrz,
                checked.is_mrz_valid,
                checked.is_name_truncated,
            )
            row.mrz_format = checked.mrz_format.value if checked.mrz_format else None
            row.mrz_checks = [check.model_dump(mode="json") for check in checked.mrz_checks]
            row.mrz_repairs = [repair.model_dump(mode="json") for repair in checked.mrz_repairs]
        fields = dict(row.fields or {})
        for name, check in checked.field_checks.items():
            if name in fields:
                fields[name] = fields[name] | {"checks": [check.check], "is_valid": check.is_valid}
        row.fields = fields

    async def set_rejected(self, document_id: str, *, user_id: str | None) -> None:
        """Mark as not an identity document (`user_id` given) or restore it (None)."""
        values = {"date_rejected": datetime.now(UTC) if user_id else None, "rejected_by": user_id}
        if user_id:
            values["person_id"] = None  # it names nobody; the next resolution links a restored one again
        await self.session.execute(
            update(IdentityDocumentTable).where(IdentityDocumentTable.id == document_id).values(**values)
        )
