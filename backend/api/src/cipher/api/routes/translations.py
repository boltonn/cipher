"""Machine translation of search hits and files into English, and analysts' corrections.

Segments are translated by pyprompt's `translate` pack on pyvllm's `translate` model and cached by
content (`translation` table), so these calls mostly read. See docs/translation.md.
"""

from contextlib import suppress
from typing import Annotated

from fastapi import APIRouter, Body, HTTPException, Query, Response
from pyparse.parsers.email import SUPPORTED_FILETYPES, EmailOptions, parse_email
from pyprompt import PromptRunner
from pyprompt.api.deps import PromptRunnerDep

from cipher.api.deps.access import DatasetAccessDep
from cipher.api.deps.authentication import CurrentUserDep
from cipher.api.deps.connections import RequestTransactionDep
from cipher.api.deps.datastores import ExtractedTextRepositoryDep
from cipher.api.deps.postgres import TranslationRepositoryDep
from cipher.api.deps.services import TranslatorServiceDep
from cipher.api.routes.files import AccessibleFileDep
from cipher.api.settings import settings
from cipher.api.utils import download_uri
from cipher.orchestration.translate import (
    TranslationUnavailableError,
    assemble,
)
from cipher.schemas.content.translation import (
    DEFAULT_TARGET_LANGUAGE,
    ChunkTranslation,
    ChunkTranslationRequest,
    FilePage,
    FileTranslation,
    TranslatedEmailBody,
    Translation,
    TranslationCorrection,
    TranslationReviewPage,
)

router = APIRouter(tags=["translations"])


@router.post("/chunks/translate", summary="Translate search hits into English", response_model=list[ChunkTranslation])
async def translate_chunks(
    runner: PromptRunnerDep,
    request: Annotated[ChunkTranslationRequest, Body(...)],
    access: DatasetAccessDep,
    translator: TranslatorServiceDep,
) -> list[ChunkTranslation]:
    """Each chunk's paragraphs translated where they aren't English; cached text costs nothing.

    Chunks outside the caller's datasets are left out. 503 when the translation model isn't running.
    """
    try:
        return await translator.chunks(
            runner,
            request.chunk_ids,
            target_language=request.target_language,
            dataset_ids=access.scope(None),
        )
    except TranslationUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


async def _file_translation(
    *,
    id: str,
    translator: TranslatorServiceDep,
    texts: ExtractedTextRepositoryDep,
    runner: PromptRunner | None,
    target_language: str,
) -> FileTranslation:
    """The file's translation; without a `runner`, only what is stored."""
    try:
        segments = await translator.segments(runner, id, target_language=target_language)
    except TranslationUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if segments is None:
        raise HTTPException(status_code=422, detail="Nothing to translate yet: extract the file's text first")
    extracted = await texts.get_by_file_id(id)
    if extracted is None:
        raise HTTPException(status_code=422, detail="Nothing to translate yet: extract the file's text first")
    return FileTranslation(
        file_id=id,
        target_language=target_language,
        text_translated=assemble(extracted.content, segments),
        segments=segments,
    )


@router.get(
    "/files/{id}/translation",
    summary="A file's text with its stored translations",
    response_model=FileTranslation,
    dependencies=[AccessibleFileDep],
)
async def get_file_translation(
    id: str,
    translator: TranslatorServiceDep,
    texts: ExtractedTextRepositoryDep,
    target_language: Annotated[str, Query(alias="targetLanguage")] = DEFAULT_TARGET_LANGUAGE,
) -> FileTranslation:
    """Reads only: segments not translated yet have no translation (`missingCount` says how many)."""
    return await _file_translation(
        id=id, translator=translator, texts=texts, runner=None, target_language=target_language
    )


@router.post(
    "/files/{id}/translation",
    summary="Translate a file's text into English",
    response_model=FileTranslation,
    dependencies=[AccessibleFileDep],
)
async def translate_file(
    runner: PromptRunnerDep,
    id: str,
    translator: TranslatorServiceDep,
    texts: ExtractedTextRepositoryDep,
    target_language: Annotated[str, Query(alias="targetLanguage")] = DEFAULT_TARGET_LANGUAGE,
) -> FileTranslation:
    """Translate the segments that aren't English and aren't cached yet, then return the whole file."""
    return await _file_translation(
        id=id, translator=translator, texts=texts, runner=runner, target_language=target_language
    )


@router.post(
    "/files/{id}/translation/email",
    summary="An email's rendered body, translated in place",
    response_model=TranslatedEmailBody,
)
async def translate_email_body(
    file: AccessibleFileDep,
    runner: PromptRunnerDep,
    id: str,
    translator: TranslatorServiceDep,
    target_language: Annotated[str, Query(alias="targetLanguage")] = DEFAULT_TARGET_LANGUAGE,
) -> TranslatedEmailBody:
    """The email's HTML with every block's text translated (links, images and styles kept).

    `html` is None for a plain-text email (its English is `/files/{id}/translation`). 503 when the
    translation model isn't running.
    """
    if file.uri is None or file.filetype not in SUPPORTED_FILETYPES:
        raise HTTPException(status_code=422, detail="Not an email")
    email = parse_email(download_uri(file.uri), filetype=file.filetype, options=EmailOptions(embed_inline_images=True))
    if not email.html:
        return TranslatedEmailBody(file_id=id)
    try:
        html = await translator.email_html(runner, email.html, file_id=id, target_language=target_language)
    except TranslationUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return TranslatedEmailBody(file_id=id, html=html)


@router.get("/files/{id}/translation/download", summary="The file itself, translated in place")
async def download_translated_file(
    file: AccessibleFileDep,
    runner: PromptRunnerDep,
    id: str,
    translator: TranslatorServiceDep,
    target_language: Annotated[str, Query(alias="targetLanguage")] = DEFAULT_TARGET_LANGUAGE,
    inline: Annotated[bool, Query(description="Show it in the browser (viewer preview) rather than download")] = False,
    page: Annotated[int | None, Query(ge=1, description="PDFs: just this page, as a one-page PDF")] = None,
) -> Response:
    """The file in English with its layout.

    Word, PowerPoint and Excel are rewritten in place; PDFs and images get English drawn over the original
    (OCR'd pages and images where OCR recorded where text sits). With `page`, a PDF is translated and
    built for that page only (the viewer's page-at-a-time view). Built once and kept
    (`TRANSLATION_CACHE_URI`) until a correction changes its English. 422 for other formats, an image OCR
    gave no positions for, or a page past the end.
    """
    if file.uri is None:
        raise HTTPException(status_code=404, detail=f"File not found: {id}")
    try:
        data = await translator.document(
            runner,
            download_uri(file.uri),
            file=file,
            target_language=target_language,
            cache_uri=settings.translation_cache_uri,
            pages=[page] if page else None,
        )
    except TranslationUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if data is None:
        raise HTTPException(status_code=422, detail=f"A translated {file.filetype.upper()} can't be built")
    stem = file.filename.rsplit(".", 1)[0]
    disposition = "inline" if inline else "attachment"
    return Response(
        content=data,
        media_type=file.mime_type,
        headers={"Content-Disposition": f'{disposition}; filename="{stem}.{target_language}.{file.filetype}"'},
    )


@router.get(
    "/files/{id}/translation/page",
    summary="The PDF page a passage is on",
    response_model=FilePage,
)
async def translated_file_page(
    file: AccessibleFileDep,
    id: str,
    translator: TranslatorServiceDep,
    offset: Annotated[int, Query(ge=0, description="Start of the passage in the file's extracted text")] = 0,
) -> FilePage:
    """Where a PDF's English view opens for a search hit: the page holding the text at `offset`.

    422 for non-PDFs and PDFs that can't be opened page by page (the viewer then builds the whole file).
    """
    if file.uri is None:
        raise HTTPException(status_code=404, detail=f"File not found: {id}")
    if file.filetype != "pdf":
        raise HTTPException(status_code=422, detail="Only PDFs are viewed a page at a time")
    try:
        return await translator.page_at_offset(download_uri(file.uri), file_id=file.id, offset=offset)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/datasets/{id}/translations/review",
    summary="Translations that failed a check",
    response_model=TranslationReviewPage,
)
async def translations_to_review(
    id: str,
    access: DatasetAccessDep,
    translations: TranslationRepositoryDep,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> TranslationReviewPage:
    """The dataset's uncorrected translations with issues to correct or accept: most repeated, then most issues."""
    access.require_read(id)
    items, total = await translations.list_for_review(dataset_ids=[id], limit=limit, offset=(page - 1) * limit)
    return TranslationReviewPage(total=total, page=page, limit=limit, data=items)


@router.put("/translations/{id}", summary="Correct a translation", response_model=Translation)
async def correct_translation(
    runner: PromptRunnerDep,
    id: str,
    correction: Annotated[TranslationCorrection, Body(...)],
    user: CurrentUserDep,
    access: DatasetAccessDep,
    translations: TranslationRepositoryDep,
    translator: TranslatorServiceDep,
    transaction: RequestTransactionDep,
) -> Translation:
    """An analyst's fix, applied everywhere the same source text appears; the model's text is kept as `textMachine`.

    The English copy on every chunk holding the passage (for keyword search) is rewritten too.

    Sending the machine text unchanged accepts it as correct. The user must be able to read a dataset the
    text was translated for.
    """
    dataset_ids = await translations.dataset_ids(id)
    if dataset_ids is None:
        raise HTTPException(status_code=404, detail="Translation not found")
    if dataset_ids:
        access.require_read(*dataset_ids)
    corrected = await translations.correct(id, text_translated=correction.text_translated, corrected_by=user.id)
    if corrected is None:
        raise HTTPException(status_code=404, detail="Translation not found")
    await transaction.commit()  # the correction is kept even if rewriting the chunks fails
    # The chunks' searchable English copy. Other passages in them are cached, so no model call; one never
    # translated (model down) leaves its chunk to be rewritten when it is.
    with suppress(TranslationUnavailableError):
        await translator.rewrite_chunks(runner, id)
    return corrected
