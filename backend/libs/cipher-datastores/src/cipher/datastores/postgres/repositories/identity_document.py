"""Identity documents found in datasets (one row per document image). See docs/proposals/identity-documents.md.

Pipeline writes go through `save`, which never overwrites a row an analyst corrected or rejected.
"""

from datetime import UTC, datetime

from sqlalchemy import func, select, true, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.identity_document import IdentityDocumentTable
from cipher.schemas.identity.identity_document import (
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


def _record(row: IdentityDocumentTable) -> IdentityDocument:
    return IdentityDocument.model_validate(row, from_attributes=True)


class PostgresIdentityDocumentRepository:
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
            .where(IdentityDocumentTable.dataset_id == dataset_id)
            .order_by(IdentityDocumentTable.date_created)
        )
        return [_record(row) for row in rows]

    async def save(self, document: IdentityDocumentCreate) -> IdentityDocument | None:
        """Insert or re-read a document image; None when an analyst corrected or rejected the stored row."""
        values = document.model_dump(mode="json")
        values["date_of_birth"], values["date_of_issue"], values["date_of_expiry"] = (
            document.date_of_birth,
            document.date_of_issue,
            document.date_of_expiry,
        )
        key = ("dataset_id", "sha256", "page_number", "person_id", "face_id")  # links are set by `link`
        statement = pg_insert(IdentityDocumentTable).values(**values)
        statement = statement.on_conflict_do_update(
            constraint="uq_identity_document_dataset_image",
            set_={name: statement.excluded[name] for name in values if name not in key},
            where=(IdentityDocumentTable.is_corrected.is_(False)) & (IdentityDocumentTable.date_rejected.is_(None)),
        ).returning(IdentityDocumentTable)
        row = (await self.session.execute(statement)).scalar_one_or_none()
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
            where.append(t.dataset_id.in_(params.dataset_ids))
        if params.person_id:
            where.append(t.person_id == params.person_id)
        if params.document_type:
            where.append(t.document_type == params.document_type)
        total = await self.session.scalar(select(func.count()).select_from(t).where(*where))
        a_file = (
            select(FileTable.id, FileTable.path)
            .where(FileTable.sha256 == t.sha256, FileTable.dataset_id == t.dataset_id)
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
            .order_by(t.date_created.desc(), t.id)
            .limit(params.limit)
            .offset(params.offset)
        )
        items = [
            IdentityDocumentPublic(
                **_record(row).model_dump(), file_id=file_id, file_path=file_path, person_name=person_name
            )
            for row, file_id, file_path, person_name in rows
        ]
        return IdentityDocumentPage(items=items, total=total or 0)

    async def get_public(self, document_id: str) -> IdentityDocumentPublic | None:
        """One document as the review list shows it."""
        row = await self.session.get(IdentityDocumentTable, document_id)
        if row is None:
            return None
        file = (
            await self.session.execute(
                select(FileTable.id, FileTable.path)
                .where(FileTable.sha256 == row.sha256, FileTable.dataset_id == row.dataset_id)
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

    async def correct(self, document_id: str, correction: IdentityDocumentCorrection, *, user_id: str) -> None:
        """Apply an analyst's edits; each edited field becomes `source: user` and the row is never re-read."""
        row = await self.session.get(IdentityDocumentTable, document_id)
        fields = dict(row.fields or {})
        for name in correction.changed:
            value = getattr(correction.fields, name)
            setattr(row, name, value)
            shown = value.value if hasattr(value, "value") else value
            fields[name] = DocumentField(
                value=None if shown is None else str(shown), source=FieldSource.USER
            ).model_dump(mode="json")
        row.fields = fields
        row.is_corrected, row.corrected_by, row.date_corrected = True, user_id, datetime.now(UTC)

    async def apply_mrz_check(self, document_id: str, checked: MrzCheckResult, *, replace_mrz: bool) -> None:
        """Store a re-checked MRZ (`replace_mrz`) and each field's result against its check digit."""
        row = await self.session.get(IdentityDocumentTable, document_id)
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
