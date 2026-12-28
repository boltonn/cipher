"""File summaries (`text_summarization`): an LLM's 2-4 sentence description of one file, made on request.

Opt-in -- an LLM call per file is too slow to run on every file of a 10k-file dataset by
default. Two ways in: the file viewer's Summarize button (`summarize_file`, one file) and
`cipher summarize` (`summarize_workflow`, enrichment-gated, concurrent). Either way the result
is kept as a summary chunk, and content-identical files (any dataset) reuse it instead of calling the model.

Storage: a summary is a chunk (`is_summary`, chunk_index -1) on the file's content key -- its text, or
for a file without text (a photo, code) its bytes -- so it is searchable like any chunk once embedded,
and every identical file shares it. Only the summary is stored: nothing is extracted to write it.

What gets summarized: a file's extracted text (documents, emails); an image as the model sees it
(resized), with any OCR text; a code file's source, read when summarizing; a table's stored sample
rows plus its column mapping.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from anyio import to_thread
from loguru import logger
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresExtractedTextRepository,
    PostgresTableMappingRepository,
)
from cipher.datastores.postgres.repositories.chunk_retrieval import PostgresChunkRetrievalRepository
from cipher.datastores.postgres.tables.file import FileTable
from cipher.orchestration.run_recorder import stop_if_llm_unreachable
from cipher.schemas.content.search import TextChunk, content_key
from cipher.schemas.ingestion.enrichment import (
    DEFAULT_FILETYPE_GROUPS,
    EnrichableType,
    EnrichmentType,
)
from cipher.schemas.ingestion.table_mapping import OTHER_FIELD, TableMappingRecord
from cipher.schemas.interaction.llm import DEFAULT_LLM_CONCURRENCY, LlmUnreachableError
from cipher.utils.uri import open_binary, read_bytes

if TYPE_CHECKING:
    from pyprompt import PromptRunner
    from sqlalchemy.ext.asyncio import AsyncSession

MIN_TEXT_CHARS = 40
TABLE_PREVIEW_ROWS = 25
TABLE_CELL_CHARS = 60
TABLE_GROUP = "table"
CODE_GROUP = "code"
IMAGE_GROUP = "image"
# Groups queued whole: they need no extracted text (tables read their mapping, code its source, images pixels).
READ_DIRECTLY = frozenset({TABLE_GROUP, CODE_GROUP, IMAGE_GROUP})
SOURCE_HEAD_BYTES = 256 * 1024
IMAGE_MAX_SIDE = 1024


@dataclass(frozen=True, slots=True)
class SummaryInput:
    title: str
    filetype: str
    content: str
    image_url: str | None = None


def _table_content(record: TableMappingRecord) -> str:
    """A table as the model reads it: what the columns hold, how rows connect, and sample rows."""
    mapping, sample = record.mapping, record.sample
    lines = [f"About {mapping.rows_estimate or len(sample.rows):,} rows."]
    typed = [f"{c.header} = {c.field_type}" for c in mapping.columns if c.field_type != OTHER_FIELD]
    if typed:
        lines.append("Columns: " + "; ".join(typed))
    for edge in mapping.edges:
        if edge.is_enabled:
            lines.append(f"Each row: {edge.src_slot} -{edge.relationship_type}-> {edge.dst_slot}")
    lines.append("| " + " | ".join(sample.headers) + " |")
    for row in sample.rows[:TABLE_PREVIEW_ROWS]:
        cells = [cell[:TABLE_CELL_CHARS].replace("|", "/").replace("\n", " ") for cell in row]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _source_head(uri: str, *, max_bytes: int = SOURCE_HEAD_BYTES) -> str:
    """The start of a code file's source (the model reads a prefix anyway), decoded leniently."""
    with open_binary(uri) as stream:
        return stream.read(max_bytes).decode("utf-8", errors="replace").strip()


def _image_data_url(uri: str, *, max_side: int = IMAGE_MAX_SIDE) -> str:
    """An image as a resized JPEG `data:` URL, what a vision model is sent."""
    from cipher.utils.images import jpeg_data_url, resized_jpeg

    return jpeg_data_url(resized_jpeg(read_bytes(uri), max_side=max_side))


async def summary_input(session: "AsyncSession", file: FileTable) -> SummaryInput | None:
    """What to summarize for a file, or None when it has nothing readable."""
    filetype = f"{file.filetype_group}, {file.filetype}"
    if file.table_sheets:
        mappings = PostgresTableMappingRepository(session=session)
        parts = []
        for sheet in file.table_sheets:
            record = await mappings.get_by_fingerprint(dataset_id=file.dataset_id, fingerprint=sheet["fingerprint"])
            if record is not None:
                label = f"Sheet {sheet['sheet']}\n" if sheet.get("sheet") else ""
                parts.append(label + _table_content(record))
        if parts:
            return SummaryInput(title=file.filename, filetype=filetype, content="\n\n".join(parts))
    extracted = (
        await PostgresExtractedTextRepository(session=session).get_by_file_id(file.id)
        if file.text_id is not None
        else None
    )
    text = extracted.content if extracted else ""
    if file.filetype_group == IMAGE_GROUP:
        image_url = await to_thread.run_sync(lambda: _image_data_url(file.uri))
        return SummaryInput(title=file.filename, filetype=filetype, content=text, image_url=image_url)
    if not text and file.filetype_group == CODE_GROUP:
        text = await to_thread.run_sync(lambda: _source_head(file.uri))
    if sum(ch.isalnum() for ch in text) < MIN_TEXT_CHARS:
        return None
    return SummaryInput(title=file.filename, filetype=filetype, content=text)


def file_content_key(file: FileTable) -> str:
    """The key a file's summary hangs on: its text, else its bytes."""
    return content_key(text_id=file.text_id, sha256=file.sha256)


Embed = Callable[[str], Awaitable[list[float]]]
"""Passage embedding for a summary chunk (the chunk store's model). None: `embed-text` fills it in later."""


async def existing_summary(session: "AsyncSession", file: FileTable) -> TextChunk | None:
    """The summary chunk of this file's content (shared by every copy, in every dataset), if any."""
    return await PostgresChunkRetrievalRepository(session=session).summary_for(content_key=file_content_key(file))


async def _store(
    session: "AsyncSession", file: FileTable, *, text: str, model: str | None, embedding: list[float] | None
) -> None:
    """Write the summary chunk of the file's content: on its text, else on its bytes."""
    await PostgresChunkRetrievalRepository(session=session).upsert_summary(
        text_id=file.text_id,
        sha256=None if file.text_id else file.sha256,
        text=text.strip(),
        generated_by=model,
        embedding=embedding,
    )


async def _summarize(runner: "PromptRunner", source: SummaryInput, *, language: str, model: str | None):  # noqa: ANN202
    return await runner.summarize(
        source.content,
        title=source.title,
        filetype=source.filetype,
        image_url=source.image_url,
        language=language,
        model=model,
    )


async def summarize_file(
    session: "AsyncSession",
    runner: "PromptRunner",
    file_id: str,
    *,
    embed: Embed | None = None,
    force: bool = False,
    language: str = "English",
    model: str | None = None,
) -> TextChunk | None:
    """Summarize one file now (the Summarize button) and return its summary chunk; None when there's nothing to read.

    Cached: the content's summary (written for any copy, in any dataset) is returned unless `force`. The caller commits.
    """
    file = await session.get(FileTable, file_id)
    if file is None:
        return None
    if not force and (cached := await existing_summary(session, file)) is not None:
        return cached
    source = await summary_input(session, file)
    if source is None:
        return None
    await session.commit()  # hold no transaction while the model works
    result = await _summarize(runner, source, language=language, model=model)
    embedding = await embed(result.summary) if embed else None
    await _store(session, file, text=result.summary, model=model or runner.model_name, embedding=embedding)
    return await existing_summary(session, file)


async def _queue(session: "AsyncSession", dataset_id: str, filetype_groups: Sequence[str]) -> int:
    """Tables, code and images by group (they need no extracted text); others as text readers (`queue_text_readers`)."""
    enrichments = PostgresEnrichmentRepository(session=session)
    count = 0
    for group in filetype_groups:
        by_group = group in READ_DIRECTLY
        queue = enrichments.queue_enrichments_by_filter if by_group else enrichments.queue_text_readers
        count += await queue(
            dataset_id=dataset_id, enrichment_type=EnrichmentType.TEXT_SUMMARIZATION, filetype_group=group
        )
    await session.commit()
    return count


async def summarize_workflow(
    session: "AsyncSession",
    dataset_id: str,
    *,
    filetype_groups: Sequence[str] = DEFAULT_FILETYPE_GROUPS[EnrichmentType.TEXT_SUMMARIZATION],
    concurrency: int = DEFAULT_LLM_CONCURRENCY,
    batch_size: int = 50,
    limit: int | None = None,
    language: str = "English",
    model: str | None = None,
) -> dict[str, int]:
    """Summarize a dataset's files (opt-in enrichment). Files already summarized (or with a summarized twin) cost nothing."""
    from pyprompt import PromptRunner, Settings

    runner = PromptRunner(Settings())
    enrichments = PostgresEnrichmentRepository(session=session)
    await _queue(session, dataset_id, filetype_groups)
    pending: dict[str, Any] = dict(
        enrichment_type=EnrichmentType.TEXT_SUMMARIZATION, enrichable_type=EnrichableType.FILE, dataset_id=dataset_id
    )
    total = await enrichments.count_pending(**pending)
    counts = {"files": 0, "llm_calls": 0, "cached": 0, "skipped": 0, "failed": 0}
    semaphore = asyncio.Semaphore(concurrency)

    async def call(source: SummaryInput):
        async with semaphore:
            try:
                return await _summarize(runner, source, language=language, model=model)
            except LlmUnreachableError:
                raise
            except Exception as exc:  # noqa: BLE001 -- one failed call fails one file, not the run
                return exc

    with tqdm(total=min(total, limit or total), desc="Summarizing", unit=" file") as progress:
        while limit is None or counts["files"] < limit:
            size = batch_size if limit is None else min(batch_size, limit - counts["files"])
            batch = await enrichments.get_pending_batch(batch_size=size, **pending)
            if not batch:
                break
            await enrichments.mark_processing(enrichment_ids=[item.enrichment.id for item in batch])
            await session.commit()

            # The session isn't safe across concurrent tasks: read everything, call the model in parallel, then write.
            # One model call per content key: a copy whose content is summarized, or queued in this batch, waits on it.
            completed, skipped, failed, todo = [], {}, {}, []
            files: dict[str, FileTable] = {}
            same_content: dict[str, list[str]] = {}
            for item in batch:
                file = await session.get(FileTable, item.resource["id"])
                if file is None:
                    skipped[item.enrichment.id] = "file gone"
                    continue
                files[item.enrichment.id] = file
                key = file_content_key(file)
                if await existing_summary(session, file) is not None:
                    counts["cached"] += 1
                    completed.append(item.enrichment.id)
                    continue
                if key in same_content:
                    same_content[key].append(item.enrichment.id)
                    continue
                try:
                    source = await summary_input(session, file)
                except (OSError, ValueError) as exc:  # unreadable bytes fail this file, not the run
                    failed[item.enrichment.id] = exc
                    continue
                if source is None:
                    skipped[item.enrichment.id] = "nothing to summarize"
                else:
                    same_content[key] = []
                    todo.append((item, source))

            results = await stop_if_llm_unreachable(
                asyncio.gather(*(call(source) for _, source in todo)),
                session=session,
                enrichment_ids=[item.enrichment.id for item in batch],
            )
            for (item, _), result in zip(todo, results, strict=True):
                waiting = same_content[file_content_key(files[item.enrichment.id])]
                if isinstance(result, Exception):
                    logger.warning(f"Summary failed for {item.resource['filename']}: {result}")
                    failed |= {enrichment_id: result for enrichment_id in [item.enrichment.id, *waiting]}
                    continue
                completed.extend(waiting)
                await _store(
                    session,
                    files[item.enrichment.id],
                    text=result.summary,
                    model=model or runner.model_name,
                    embedding=None,  # `cipher embed-text` embeds summary chunks (no model loaded here)
                )
                completed.append(item.enrichment.id)
                counts["llm_calls"] += 1

            if completed:
                await enrichments.mark_completed_batch(completed)
            if skipped:
                await enrichments.mark_skipped(skipped)
            await enrichments.mark_failed(failed)
            await session.commit()
            counts["files"] += len(batch)
            counts["skipped"] += len(skipped)
            counts["failed"] += len(failed)
            progress.update(len(batch))

    await runner.aclose()
    logger.success(f"Summaries for dataset {dataset_id}: {counts}")
    return counts
