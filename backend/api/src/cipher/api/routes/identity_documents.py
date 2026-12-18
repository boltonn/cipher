"""Identity documents found by `cipher read-identity-documents`: review, correct, reject.

A correction re-writes the document's record (name, number, attribute claims) so the next
`resolve-entities` matches the corrected values; corrected and rejected rows are never re-read.
See docs/proposals/identity-documents.md.
"""

import io
from typing import Annotated

from face.utils.align import landmarks_turn
from face.utils.detection import open_upright
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.api.deps.access import DatasetAccessDep
from cipher.api.deps.authentication import CurrentUserDep
from cipher.api.deps.postgres import FileDatastoreDep, IdentityDocumentDatastoreDep
from cipher.api.routes.files import get_accessible_file
from cipher.api.utils import download_uri
from cipher.datastores.postgres.tables.face import FaceTable
from cipher.datastores.postgres.tables.image import ImageTable
from cipher.orchestration.identity_document_checks import check_mrz
from cipher.orchestration.identity_document_records import DocumentRecorder
from cipher.schemas._base.common import PaginatedResponse
from cipher.schemas.identity.identity_document import (
    DocumentConflict,
    IdentityDocument,
    IdentityDocumentCorrection,
    IdentityDocumentListParams,
    IdentityDocumentPublic,
    IdentityDocumentType,
    MrzCheckRequest,
    MrzCheckResult,
)

router = APIRouter(prefix="/identity-documents", tags=["identity documents"])


async def _accessible(id: str, access: DatasetAccessDep, datastore: IdentityDocumentDatastoreDep):
    document = await _public(datastore, id)
    access.require_any(document.dataset_ids)
    return document


async def _stored(datastore: IdentityDocumentDatastoreDep, id: str) -> IdentityDocument:
    stored = await datastore.get(id)
    if stored is None:
        raise HTTPException(status_code=404, detail=f"Identity document not found: {id}")
    return stored


async def _public(datastore: IdentityDocumentDatastoreDep, id: str) -> IdentityDocumentPublic:
    public = await datastore.get_public(id)
    if public is None:
        raise HTTPException(status_code=404, detail=f"Identity document not found: {id}")
    public.page_turn = await _page_turn(datastore.session, document=public)
    return public


async def _page_turn(session: AsyncSession, *, document: IdentityDocument) -> int:
    """The quarter turn that shows an image document upright, from its portrait's eyes; 0 for a PDF page."""
    if document.face_id is None:
        return 0
    row = (
        await session.execute(
            select(FaceTable.landmarks, ImageTable.width, ImageTable.height)
            .join(ImageTable, ImageTable.id == FaceTable.image_id)
            .where(FaceTable.id == document.face_id, FaceTable.image_id == document.sha256)
        )
    ).first()
    return landmarks_turn(row.landmarks or [], width=row.width, height=row.height) if row else 0


AccessibleDocumentDep = Annotated[IdentityDocumentPublic, Depends(_accessible)]


@router.get("", summary="Identity documents for review", response_model=PaginatedResponse)
async def list_identity_documents(
    access: DatasetAccessDep,
    datastore: IdentityDocumentDatastoreDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
    person_id: Annotated[str | None, Query(alias="personId")] = None,
    sha256: str | None = None,
    document_type: Annotated[IdentityDocumentType | None, Query(alias="documentType")] = None,
    is_rejected: Annotated[bool, Query(alias="isRejected")] = False,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=500)] = 25,
) -> PaginatedResponse:
    """Newest first; rejected documents only with `isRejected`."""
    params = IdentityDocumentListParams(
        dataset_ids=access.scope(dataset_ids),
        person_id=person_id,
        sha256=sha256,
        document_type=document_type,
        is_rejected=is_rejected,
        limit=limit,
        offset=(page - 1) * limit,
    )
    found = await datastore.list_documents(params)
    return PaginatedResponse(total=found.total, page=page, limit=limit, data=found.items)


@router.get("/conflicts", summary="People whose documents disagree", response_model=list[DocumentConflict])
async def list_document_conflicts(
    access: DatasetAccessDep,
    datastore: IdentityDocumentDatastoreDep,
    dataset_ids: Annotated[list[str] | None, Query(alias="datasetIds")] = None,
    person_id: Annotated[str | None, Query(alias="personId")] = None,
) -> list[DocumentConflict]:
    """Date of birth, sex or place of birth differs between a person's documents; those whose portraits show one face first.

    Correct the document that is wrong and the person drops off the list.
    """
    return await datastore.conflicts(dataset_ids=access.scope(dataset_ids), person_id=person_id)


@router.post("/check-mrz", summary="Check MRZ text and field values", response_model=MrzCheckResult)
async def check_mrz_text(request: MrzCheckRequest) -> MrzCheckResult:
    """Every check digit and repair of the lines, and each field against the check digit covering it; stores nothing."""
    return check_mrz(request.mrz, fields=request.fields)


@router.get("/{id}", summary="One identity document", response_model=IdentityDocumentPublic)
async def get_identity_document(document: AccessibleDocumentDep) -> IdentityDocumentPublic:
    """Every field with where it came from, the MRZ checks and repairs."""
    return document


@router.get("/{id}/image", summary="The document's page as a JPEG")
async def identity_document_image(
    document: AccessibleDocumentDep,
    access: DatasetAccessDep,
    files: FileDatastoreDep,
    datastore: IdentityDocumentDatastoreDep,
    max_dim: Annotated[int, Query(ge=64, le=4096, alias="max")] = 1600,
    turn: Annotated[int | None, Query(ge=0, lt=360, multiple_of=90)] = None,
) -> Response:
    """The image, or the PDF page the document is on, fitted to `max` pixels.

    Turned counter-clockwise by `turn` degrees; by default upright by its portrait (`pageTurn`).
    """
    if document.file_id is None:
        raise HTTPException(status_code=404, detail="No file holds this document")
    file = await get_accessible_file(file_id=document.file_id, datastore=files, access=access)
    if file.uri is None:
        raise HTTPException(status_code=404, detail="The file's bytes aren't stored")
    data = download_uri(file.uri)
    if data[:5] == b"%PDF-":
        import pypdfium2  # noqa: PLC0415

        pdf = pypdfium2.PdfDocument(data)
        try:
            page = pdf[document.page_number - 1]
            width, height = page.get_size()
            image = page.render(scale=max_dim / max(width, height)).to_pil().convert("RGB")
        finally:
            pdf.close()
    else:
        image = open_upright(data)
        image.thumbnail((max_dim, max_dim))
    quarter_turn = await _page_turn(datastore.session, document=document) if turn is None else turn
    if quarter_turn:
        image = image.rotate(quarter_turn, expand=True)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=88)
    return Response(
        content=buffer.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"}
    )


@router.put("/{id}", summary="Correct an identity document", response_model=IdentityDocumentPublic)
async def correct_identity_document(
    correction: IdentityDocumentCorrection,
    document: AccessibleDocumentDep,
    user: CurrentUserDep,
    datastore: IdentityDocumentDatastoreDep,
) -> IdentityDocumentPublic:
    """Edited fields become the analyst's (`source: user`), the MRZ (when sent) is re-parsed, every check re-run.

    The record is re-written for the next resolution.
    """
    if correction.mrz is not None and (error := check_mrz(correction.mrz).error):
        raise HTTPException(status_code=422, detail=f"The MRZ can't be read: {error}")
    await datastore.correct(document.id, correction, user_id=user.id)
    await datastore.session.flush()
    stored = await _stored(datastore, document.id)
    mrz = correction.mrz if correction.mrz is not None else stored.mrz
    await datastore.apply_mrz_check(document.id, check_mrz(mrz, fields=stored), replace_mrz=correction.mrz is not None)
    await datastore.session.flush()
    stored = await _stored(datastore, document.id)
    await DocumentRecorder(datastore.session).record(stored)
    return await _public(datastore, document.id)


@router.post("/{id}/reject", summary="Not an identity document", response_model=IdentityDocumentPublic)
async def reject_identity_document(
    document: AccessibleDocumentDep, user: CurrentUserDep, datastore: IdentityDocumentDatastoreDep
) -> IdentityDocumentPublic:
    """Its record is removed, so it no longer names anyone; the pipeline never re-reads it."""
    await datastore.set_rejected(document.id, user_id=user.id)
    await datastore.session.flush()
    await DocumentRecorder(datastore.session).record(await _stored(datastore, document.id))
    return await _public(datastore, document.id)


@router.delete("/{id}/reject", summary="Undo a rejection", response_model=IdentityDocumentPublic)
async def restore_identity_document(
    document: AccessibleDocumentDep, datastore: IdentityDocumentDatastoreDep
) -> IdentityDocumentPublic:
    """The document's record is written again."""
    await datastore.set_rejected(document.id, user_id=None)
    await datastore.session.flush()
    await DocumentRecorder(datastore.session).record(await _stored(datastore, document.id))
    return await _public(datastore, document.id)
