"""Pipeline functions a route runs in its request's transaction, bound here so no route handles a session.

Each class is a few functions of `cipher.orchestration` on the request's session: nothing here commits, except
that the functions that wait on a model save what came before the wait (they say so).
"""

from dataclasses import dataclass
from typing import Annotated

from clir.api.deps import AsyncTextEmbeddingModel, TextEmbeddingModelDep
from fastapi import Depends
from pyprompt import PromptRunner
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.api.deps.connections import Datastores, DatastoresDep, SessionDep, chunk_retrieval_repository
from cipher.orchestration import correct_text, translate
from cipher.orchestration.ambiguous_names import take_apart
from cipher.orchestration.extract_events import suggest_file_events
from cipher.orchestration.extract_tables import requeue_mapping_files
from cipher.orchestration.identity_document_links import birth_date_matches
from cipher.orchestration.identity_document_records import DocumentRecorder
from cipher.orchestration.resolve_entities import suggest_merges_for_entity
from cipher.orchestration.resolve_locations import place_entities
from cipher.orchestration.summarize import summarize_file
from cipher.places.gazetteer import Place
from cipher.schemas.content.layout import PageBlock
from cipher.schemas.content.search import TextChunk
from cipher.schemas.content.text_correction import (
    PageBlockCreate,
    PageBlockUpdate,
    TextCorrectionRequest,
    TextCorrectionSummary,
)
from cipher.schemas.content.translation import ChunkTranslation, FilePage, TranslatedSegment
from cipher.schemas.graph.event import EventSuggestion
from cipher.schemas.ingestion.enrichment import EnrichmentType
from cipher.schemas.ingestion.file import File
from cipher.schemas.ingestion.table_mapping import TableMappingRecord


@dataclass(frozen=True)
class FileReaderService:
    """What the LLM reads in one file (`orchestration/summarize.py`, `extract_events.py`)."""

    session: AsyncSession
    model: AsyncTextEmbeddingModel

    async def summarize(self, runner: PromptRunner, file_id: str, *, force: bool) -> TextChunk | None:
        """The file's summary chunk, written and embedded first if there is none; None with nothing to read."""

        async def embed(text: str) -> list[float]:
            return await self.model.infer(text=text, task="retrieval", is_query=False)

        return await summarize_file(self.session, runner, file_id, embed=embed, force=force)

    async def suggest_events(self, runner: PromptRunner, file: File, *, travel_only: bool) -> list[EventSuggestion]:
        """The events the LLM finds in the file's text; nothing is stored."""
        return await suggest_file_events(
            self.session, runner, file.id, dataset_id=file.dataset_id, travel_only=travel_only
        )


@dataclass(frozen=True)
class TextEditorService:
    """An analyst's corrections to OCR'd text and its blocks (`orchestration/correct_text.py`)."""

    session: AsyncSession
    stores: Datastores
    model: AsyncTextEmbeddingModel

    async def correct(
        self, file_id: str, request: TextCorrectionRequest, *, corrected_by: str
    ) -> TextCorrectionSummary:
        """Replace the text, moving its mentions and chunks along."""
        return await correct_text.correct_text(
            self.session,
            file_id=file_id,
            content=request.content,
            corrected_by=corrected_by,
            chunk_store=chunk_retrieval_repository(self.session, stores=self.stores),
            rerun=request.rerun,
            embed=self.model.encode_passages,
            tokenizer=self.model.tokenizer,
            dry_run=request.dry_run,
        )

    async def correct_block(self, file_id: str, index: int, update: PageBlockUpdate, *, corrected_by: str) -> PageBlock:
        """Set where a block sits, its label and/or its text."""
        return await correct_text.correct_block(
            self.session,
            file_id=file_id,
            index=index,
            box=update.box,
            label=update.label,
            block_text=update.text,
            corrected_by=corrected_by,
        )

    async def merge_blocks(self, file_id: str, indexes: list[int], *, corrected_by: str) -> PageBlock:
        """Merge blocks into one box; the text is unchanged."""
        return await correct_text.merge_blocks(
            self.session, file_id=file_id, indexes=indexes, corrected_by=corrected_by
        )

    async def add_block(self, file_id: str, block: PageBlockCreate, *, corrected_by: str) -> TextCorrectionSummary:
        """Add a block of text OCR missed."""
        return await correct_text.add_block(
            self.session,
            file_id=file_id,
            page=block.page,
            box=block.box,
            text=block.text,
            corrected_by=corrected_by,
            chunk_store=chunk_retrieval_repository(self.session, stores=self.stores),
            rerun=block.rerun,
            embed=self.model.encode_passages,
            tokenizer=self.model.tokenizer,
            dry_run=block.dry_run,
        )

    async def remove_block(
        self, file_id: str, index: int, *, corrected_by: str, rerun: list[EnrichmentType], dry_run: bool
    ) -> TextCorrectionSummary:
        """Remove a block and its text."""
        return await correct_text.remove_block(
            self.session,
            file_id=file_id,
            index=index,
            corrected_by=corrected_by,
            chunk_store=chunk_retrieval_repository(self.session, stores=self.stores),
            rerun=rerun,
            embed=self.model.encode_passages,
            tokenizer=self.model.tokenizer,
            dry_run=dry_run,
        )


@dataclass(frozen=True)
class TranslatorService:
    """Translations of hits and files (`orchestration/translate.py`); cached text needs no model call."""

    session: AsyncSession

    async def chunks(
        self, runner: PromptRunner, chunk_ids: list[str], *, target_language: str, dataset_ids: list[str] | None
    ) -> list[ChunkTranslation]:
        """Search hits, limited to `dataset_ids` (None = all)."""
        return await translate.translate_chunks(
            self.session, runner, chunk_ids, target_language=target_language, dataset_ids=dataset_ids
        )

    async def segments(
        self, runner: PromptRunner | None, file_id: str, *, target_language: str
    ) -> list[TranslatedSegment] | None:
        """A file's text by segment; without a `runner`, only stored translations. None when it has no text."""
        found = await translate.file_segments(self.session, runner, file_id, target_language=target_language)
        return found[0] if found else None

    async def email_html(self, runner: PromptRunner, html: str, *, file_id: str, target_language: str) -> str:
        """An email's HTML with each block translated in place."""
        return await translate.translated_email_html(
            self.session, runner, html, file_id=file_id, target_language=target_language
        )

    async def document(
        self,
        runner: PromptRunner,
        data: bytes,
        *,
        file: File,
        target_language: str,
        cache_uri: str | None,
        pages: list[int] | None,
    ) -> bytes | None:
        """The file itself translated in place; None for formats that can't be rewritten."""
        return await translate.translated_document(
            self.session,
            runner,
            data,
            filetype=file.filetype,
            file_id=file.id,
            target_language=target_language,
            cache_uri=cache_uri,
            pages=pages,
        )

    async def page_at_offset(self, data: bytes, *, file_id: str, offset: int) -> FilePage:
        """The PDF page a passage is on."""
        return await translate.page_at_offset(self.session, data, file_id=file_id, offset=offset)

    async def rewrite_chunks(self, runner: PromptRunner, translation_id: str) -> None:
        """Rebuild the searchable English of every chunk holding a corrected passage."""
        await translate.rewrite_chunk_english(self.session, runner, translation_id)


@dataclass(frozen=True)
class EntityCuratorService:
    """Resolution's own functions, for an analyst's decision on one entity."""

    session: AsyncSession

    async def take_apart(self, entity_id: str, *, reviewed_by: str) -> list[str]:
        """Undo an auto-created entity as ambiguous; its name group keys."""
        return await take_apart(self.session, entity_id=entity_id, reviewed_by=reviewed_by)

    async def place_entity(self, place: Place, *, dataset_ids: list[str]) -> str:
        """The shared entity of a gazetteer place, created on first sight."""
        return (await place_entities(self.session, [place], dataset_ids=dataset_ids))[place.id]

    async def suggest_merges(self, entity_id: str) -> int:
        """Propose the entity's possible duplicates now; the suggestions filed."""
        return await suggest_merges_for_entity(self.session, entity_id)

    async def birth_date_matches(self, person_id: str) -> list[str]:
        """Other people with this person's date of birth and an agreeing name."""
        return await birth_date_matches(self.session, person_id)


@dataclass(frozen=True)
class TableQueueService:
    """The queue `cipher emit-tables` reads."""

    session: AsyncSession

    async def requeue(self, mapping: TableMappingRecord) -> None:
        """Queue every file using the mapping again."""
        await requeue_mapping_files(self.session, mapping)


async def get_file_reader_service(session: SessionDep, model: TextEmbeddingModelDep) -> FileReaderService:
    """LLM reads of one file."""
    return FileReaderService(session=session, model=model)


async def get_text_editor_service(
    session: SessionDep, stores: DatastoresDep, model: TextEmbeddingModelDep
) -> TextEditorService:
    """OCR text corrections."""
    return TextEditorService(session=session, stores=stores, model=model)


async def get_translator_service(session: SessionDep) -> TranslatorService:
    """Translations."""
    return TranslatorService(session=session)


async def get_entity_curator_service(session: SessionDep) -> EntityCuratorService:
    """Resolution functions for one entity."""
    return EntityCuratorService(session=session)


async def get_document_recorder(session: SessionDep) -> DocumentRecorder:
    """Writes an identity document's record."""
    return DocumentRecorder(session)


async def get_table_queue_service(session: SessionDep) -> TableQueueService:
    """The table queue."""
    return TableQueueService(session=session)


FileReaderServiceDep = Annotated[FileReaderService, Depends(get_file_reader_service)]
TextEditorServiceDep = Annotated[TextEditorService, Depends(get_text_editor_service)]
TranslatorServiceDep = Annotated[TranslatorService, Depends(get_translator_service)]
EntityCuratorServiceDep = Annotated[EntityCuratorService, Depends(get_entity_curator_service)]
DocumentRecorderDep = Annotated[DocumentRecorder, Depends(get_document_recorder)]
TableQueueServiceDep = Annotated[TableQueueService, Depends(get_table_queue_service)]
