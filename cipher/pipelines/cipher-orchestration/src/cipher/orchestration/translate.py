"""Translation (`translation`): non-English text into English, segment by segment, cached by content.

A file's extracted text is cut into segments at paragraph breaks (long paragraphs at line or
sentence ends). Each segment's language is detected; segments already in English are left as
they are. The rest are looked up in the `translation` table by content key, and only the misses
go to pyprompt's `translate` pack (Gemma 4 on pyvllm's `translate` server), with URLs, addresses
and codes swapped for placeholders (pyselectors). So a paragraph repeated across files and
datasets is translated once, and an analyst's correction shows everywhere.

Three ways in, one code path: search hits (`translate_chunks`, `POST /chunks/translate`), one
file on request (`translate_file`, `POST /files/{id}/translation`), and a whole dataset ahead of
time (`translate_workflow`, `cipher translate`).
"""

import asyncio
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from loguru import logger
from openai import APIConnectionError, NotFoundError
from sqlalchemy import text as sa_text
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresExtractedTextRepository,
    PostgresTranslationRepository,
)
from cipher.orchestration.language import detect_language, detect_languages, language_name, needs_translation
from cipher.schemas.content.document import DocumentMetadata
from cipher.schemas.content.translation import (
    DEFAULT_TARGET_LANGUAGE,
    ChunkTranslation,
    TranslatedSegment,
    Translation,
    TranslationIssue,
    translation_id,
)
from cipher.schemas.ingestion.enrichment import (
    DEFAULT_FILETYPE_GROUPS,
    TEXT_NATIVE_GROUPS,
    EnrichableType,
    EnrichmentType,
)

if TYPE_CHECKING:
    from pyprompt import PromptRunner
    from sqlalchemy.ext.asyncio import AsyncSession

    from cipher.schemas.content.layout import DocumentLayout

MAX_SEGMENT_CHARS = 2000
DEFAULT_CONCURRENCY = 64
_PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n\s*")
_LINE_END = re.compile(r"\n")
_FORMAT_TAG = re.compile(r"</?s\d+>")
_SENTENCE_END = re.compile(r"(?<=[.!?。؟])\s+")


class TranslationUnavailableError(RuntimeError):
    """The translation model isn't answering."""


@dataclass(frozen=True, slots=True)
class Segment:
    """A span of a source text to translate as one piece."""

    start: int
    end: int
    text: str


def _split_long(text: str, start: int) -> list[Segment]:
    """Cut an over-long paragraph at line ends, else sentence ends, else hard, into pieces of at most `MAX_SEGMENT_CHARS`."""
    if len(text) <= MAX_SEGMENT_CHARS:
        return [Segment(start, start + len(text), text)]
    for boundary in (_LINE_END, _SENTENCE_END):
        pieces, piece_start, last_cut = [], 0, 0
        for cut in [match.end() for match in boundary.finditer(text)] + [len(text)]:
            if cut - piece_start > MAX_SEGMENT_CHARS and last_cut > piece_start:
                pieces.append((piece_start, last_cut))
                piece_start = last_cut
            last_cut = cut
        pieces.append((piece_start, len(text)))
        if len(pieces) > 1:
            out = []
            for piece_start, piece_end in pieces:
                piece = text[piece_start:piece_end]
                if body := piece.strip():
                    out += _split_long(body, start + piece_start + len(piece) - len(piece.lstrip()))
            return out
    return [
        Segment(
            start + offset,
            start + min(offset + MAX_SEGMENT_CHARS, len(text)),
            text[offset : offset + MAX_SEGMENT_CHARS],
        )
        for offset in range(0, len(text), MAX_SEGMENT_CHARS)
    ]


def segment_text(text: str, *, start: int = 0, end: int | None = None) -> list[Segment]:
    """The paragraphs of `text` that overlap [start, end), whole, as segments (whitespace between them left out)."""
    end = len(text) if end is None else end
    segments, cursor = [], 0
    for match in [*_PARAGRAPH_BREAK.finditer(text), None]:
        stop = match.start() if match else len(text)
        paragraph = text[cursor:stop]
        leading = len(paragraph) - len(paragraph.lstrip())
        body = paragraph.strip()
        if body and cursor + leading < end and stop > start:
            segments += _split_long(body, cursor + leading)
        if match is None or cursor >= end:
            break
        cursor = match.end()
    return segments


MIN_LETTERS_FOR_LANGUAGE_CHECK = 40


def _wrong_language(text: str, target_language: str) -> bool:
    if sum(character.isalpha() for character in text) < MIN_LETTERS_FOR_LANGUAGE_CHECK:
        return False
    detected = detect_language(text)
    return detected is not None and detected != target_language


async def translate_texts(
    session: "AsyncSession",
    runner: "PromptRunner",
    texts: Sequence[tuple[str, str | None]],
    *,
    target_language: str = DEFAULT_TARGET_LANGUAGE,
    concurrency: int = DEFAULT_CONCURRENCY,
    dataset_id: str | None = None,
) -> tuple[dict[str, Translation], int]:
    """Translations of (text, detected language) pairs by `translation_id`, calling the model only for uncached text.

    Each translation also records its source text and `dataset_id` (the dataset the text came from), which
    the review list reads.

    Returns:
        The translations by id, and how many model calls were made.
    """
    from pyselectors import protected_spans

    repository = PostgresTranslationRepository(session=session)
    wanted = {translation_id(text, target_language=target_language): (text, language) for text, language in texts}
    found = await repository.get_many(list(wanted))
    missing = {key: value for key, value in wanted.items() if key not in found}
    if not missing:
        await repository.record({key: text for key, (text, _) in wanted.items()}, dataset_id=dataset_id)
        return found, 0
    gate = asyncio.Semaphore(concurrency)
    target_name = language_name(target_language) or "English"

    async def one(key: str, text: str, language: str | None) -> Translation:
        async with gate:
            try:
                result = await runner.translate(
                    text,
                    source_language=language_name(language),
                    target_language=target_name,
                    protected_spans=protected_spans(text, language=language),
                )
            except (APIConnectionError, NotFoundError) as exc:
                raise TranslationUnavailableError(
                    "The translation model isn't running -- start it with `pyvllm up translate` (analytics/pyvllm)"
                ) from exc
        issues = list(result.issues)
        if await asyncio.to_thread(_wrong_language, result.text, target_language):
            issues.append(TranslationIssue.WRONG_LANGUAGE)
        return Translation(
            id=key,
            source_language=language,
            target_language=target_language,
            text_translated=result.text,
            model=result.model,
            issues=issues,
        )

    made = await asyncio.gather(*(one(key, text, language) for key, (text, language) in missing.items()))
    await repository.store(made)
    await repository.record({key: text for key, (text, _) in wanted.items()}, dataset_id=dataset_id)
    return found | {translation.id: translation for translation in made}, len(made)


async def translate_query(
    session: "AsyncSession",
    runner: "PromptRunner",
    query: str,
    *,
    languages: Sequence[str],
    concurrency: int = DEFAULT_CONCURRENCY,
) -> list[tuple[str, str]]:
    """(language, query in that language) for each of `languages` other than the query's own; cached like passages.

    For keyword search across languages: semantic search already matches across languages, keyword search
    only matches the words typed.
    """
    source = detect_language(query)
    results = []
    for language in languages:
        if language == source:
            continue
        translations, _ = await translate_texts(
            session, runner, [(query, source)], target_language=language, concurrency=concurrency
        )
        translated = translations[translation_id(query, target_language=language)].text_translated.strip()
        if translated and translated.casefold() != query.strip().casefold():
            results.append((language, translated))
    await session.commit()
    return results


def _languages(segments: Sequence[Segment], candidates: set[str]) -> list[str | None]:
    return detect_languages([segment.text for segment in segments], candidates=candidates or None)


@dataclass(frozen=True, slots=True)
class _Plan:
    """Segments of one text and the language detected for each."""

    segments: list[Segment]
    languages: list[str | None]

    def todo(self, target_language: str) -> list[tuple[str, str | None]]:
        return [
            (segment.text, language)
            for segment, language in zip(self.segments, self.languages, strict=True)
            if needs_translation(segment.text, language, target_language=target_language)
        ]

    def fill(self, translations: dict[str, Translation], target_language: str) -> list[TranslatedSegment]:
        return [
            TranslatedSegment(
                start_offset=segment.start,
                end_offset=segment.end,
                text=segment.text,
                language=language,
                needs_translation=needs_translation(segment.text, language, target_language=target_language),
                translation=translations.get(translation_id(segment.text, target_language=target_language))
                if needs_translation(segment.text, language, target_language=target_language)
                else None,
            )
            for segment, language in zip(self.segments, self.languages, strict=True)
        ]


async def _plan(segments: list[Segment], candidates: set[str]) -> _Plan:
    return _Plan(segments=segments, languages=await asyncio.to_thread(_languages, segments, candidates))


def assemble(text: str, segments: Sequence[TranslatedSegment], *, offset: int = 0) -> str:
    """`text` with every translated segment replaced by its translation (offsets relative to `offset`)."""
    parts, cursor = [], 0
    for segment in sorted(segments, key=lambda s: s.start_offset):
        start, end = segment.start_offset - offset, segment.end_offset - offset
        if segment.translation is None or start < cursor or start < 0 or end > len(text):
            continue
        parts += [text[cursor:start], segment.translation.text_translated]
        cursor = end
    return "".join(parts) + text[cursor:]


async def translate_chunks(
    session: "AsyncSession",
    runner: "PromptRunner",
    chunk_ids: Sequence[str],
    *,
    target_language: str = DEFAULT_TARGET_LANGUAGE,
    concurrency: int = DEFAULT_CONCURRENCY,
    dataset_ids: list[str] | None = None,
) -> list[ChunkTranslation]:
    """Search hits in `target_language`: each chunk's paragraphs, whole, translated where they need it.

    Args:
        session: Database session.
        runner: Prompt runner with the `translate` pack.
        chunk_ids: Chunks to translate, returned in this order (unknown or out-of-scope ids are left out).
        target_language: ISO 639-1 to translate into.
        concurrency: Model calls in flight at once.
        dataset_ids: Only chunks in these datasets (the caller's access); None for all.
    """
    scope = " AND c.dataset_id = ANY(:datasets)" if dataset_ids is not None else ""
    rows = (
        await session.execute(
            sa_text(
                "SELECT c.id, c.dataset_id, c.file_id, c.start_offset, c.end_offset, c.text, c.language, e.content "
                "FROM chunk c LEFT JOIN extracted_text e ON e.file_id = c.file_id "
                f"WHERE c.id = ANY(:ids) AND NOT c.is_summary{scope}"
            ),
            {"ids": list(chunk_ids), **({"datasets": dataset_ids} if dataset_ids is not None else {})},
        )
    ).all()
    # Whole paragraphs of the file's text, so a hit shares its translations with the file view and `cipher translate`.
    sources = {
        row.id: (row.content, row.start_offset, row.end_offset)
        if row.content and row.content[row.start_offset : row.end_offset] == row.text
        else (row.text, 0, len(row.text))
        for row in rows
    }
    segments_by_chunk = {
        chunk_id: segment_text(text, start=start, end=end) for chunk_id, (text, start, end) in sources.items()
    }
    plan = await _plan(
        [segment for segments in segments_by_chunk.values() for segment in segments],
        {row.language for row in rows if row.language},
    )
    translations, _ = await translate_texts(
        session, runner, plan.todo(target_language), target_language=target_language, concurrency=concurrency
    )
    translated = plan.fill(translations, target_language)
    out, cursor = [], 0
    for row in rows:
        mine = translated[cursor : cursor + len(segments_by_chunk[row.id])]
        cursor += len(mine)
        await PostgresTranslationRepository(session=session).record(
            {segment.translation.id: segment.text for segment in mine if segment.translation},
            dataset_id=row.dataset_id,
        )
        text, start, end = sources[row.id]
        if mine:
            start, end = min(start, mine[0].start_offset), max(end, mine[-1].end_offset)
        out.append(
            ChunkTranslation(
                chunk_id=row.id,
                language=row.language,
                text_translated=assemble(text[start:end], mine, offset=start),
                segments=mine,
            )
        )
    await session.commit()
    order = {chunk_id: index for index, chunk_id in enumerate(chunk_ids)}
    return sorted(out, key=lambda chunk: order.get(chunk.chunk_id, len(order)))


async def _file_languages(session: "AsyncSession", file_id: str) -> set[str]:
    rows = await session.execute(
        sa_text(
            "SELECT DISTINCT language FROM chunk WHERE language IS NOT NULL AND NOT is_summary "
            "AND (file_id = :f OR duplicate_file_ids @> to_jsonb(cast(:f as text)))"
        ),
        {"f": file_id},
    )
    return set(rows.scalars())


async def _file_dataset(session: "AsyncSession", file_id: str | None) -> str | None:
    if file_id is None:
        return None
    return await session.scalar(sa_text("SELECT dataset_id FROM file WHERE id = :f"), {"f": file_id})


async def _file_plan(session: "AsyncSession", file_id: str) -> _Plan | None:
    extracted = await PostgresExtractedTextRepository(session=session).get_by_file_id(file_id)
    if extracted is None or not extracted.content.strip():
        return None
    return await _plan(segment_text(extracted.content), await _file_languages(session, file_id))


async def file_segments(
    session: "AsyncSession",
    runner: "PromptRunner | None",
    file_id: str,
    *,
    target_language: str = DEFAULT_TARGET_LANGUAGE,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> tuple[list[TranslatedSegment], int] | None:
    """A file's extracted text as segments with their translations, and the model calls made; None without text.

    With no `runner`, only stored translations are filled in (segments still to translate have none).
    """
    plan = await _file_plan(session, file_id)
    if plan is None:
        return None
    todo = plan.todo(target_language)
    if runner is None:
        found = await PostgresTranslationRepository(session=session).get_many(
            [translation_id(text, target_language=target_language) for text, _ in todo]
        )
        return plan.fill(found, target_language), 0
    translations, calls = await translate_texts(
        session,
        runner,
        todo,
        target_language=target_language,
        concurrency=concurrency,
        dataset_id=await _file_dataset(session, file_id),
    )
    return plan.fill(translations, target_language), calls


async def _layout_replacements(
    session: "AsyncSession",
    runner: "PromptRunner",
    layout: "DocumentLayout",
    *,
    target_language: str,
    concurrency: int,
    dataset_id: str | None,
) -> dict[str, str]:
    """Segment id -> translated text, for the layout's segments that aren't in `target_language`."""
    plain = [_FORMAT_TAG.sub("", segment.text) for segment in layout.segments]
    languages = await asyncio.to_thread(detect_languages, plain)
    wanted = {
        segment.id: (segment.text, language)
        for segment, text, language in zip(layout.segments, plain, languages, strict=True)
        if needs_translation(text, language, target_language=target_language)
    }
    translations, _ = await translate_texts(
        session,
        runner,
        list(wanted.values()),
        target_language=target_language,
        concurrency=concurrency,
        dataset_id=dataset_id,
    )
    await session.commit()
    return {
        segment_id: translations[key].text_translated
        for segment_id, (text, _) in wanted.items()
        if (key := translation_id(text, target_language=target_language)) in translations
    }


async def translated_email_html(
    session: "AsyncSession",
    runner: "PromptRunner",
    document: str,
    *,
    file_id: str | None = None,
    target_language: str = DEFAULT_TARGET_LANGUAGE,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> str:
    """An email's HTML body with each block's text translated in place (links, images, styles kept)."""
    from pyparse.layout import read_html, write_html

    layout = await asyncio.to_thread(read_html, document)
    replacements = await _layout_replacements(
        session,
        runner,
        layout,
        target_language=target_language,
        concurrency=concurrency,
        dataset_id=await _file_dataset(session, file_id),
    )
    return await asyncio.to_thread(write_html, document, replacements)


async def translated_document(
    session: "AsyncSession",
    runner: "PromptRunner",
    data: bytes,
    *,
    filetype: str,
    file_id: str | None = None,
    target_language: str = DEFAULT_TARGET_LANGUAGE,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> bytes | None:
    """The file itself with its text translated in place; None for formats that can't be rewritten.

    Word, PowerPoint and Excel files are rewritten (formatting kept); PDFs with a text layer get an English layer over the
    original pages, except the pages OCR read (`file_id`'s `ocr_pages`), whose text layer is empty or unusable.

    Reads the file's own structure (pyparse `layout`), not its extracted text, so paragraphs, table cells,
    headers and inline formatting land where they were.
    """
    from pyparse.layout import (
        LAYOUT_FILETYPES,
        read_docx,
        read_office_zip,
        read_pdf,
        write_docx,
        write_office_zip,
        write_pdf_overlay,
    )

    if filetype not in LAYOUT_FILETYPES:
        return None
    if filetype == "pdf":
        extracted = await PostgresExtractedTextRepository(session=session).get_by_file_id(file_id) if file_id else None
        metadata = extracted.metadata if extracted and isinstance(extracted.metadata, DocumentMetadata) else None
        layout = await asyncio.to_thread(read_pdf, data, skip_pages=set(metadata.ocr_pages) if metadata else set())
    elif filetype == "docx":
        layout = await asyncio.to_thread(read_docx, data)
    else:
        layout = await asyncio.to_thread(read_office_zip, data, filetype=filetype)
    replacements = await _layout_replacements(
        session,
        runner,
        layout,
        target_language=target_language,
        concurrency=concurrency,
        dataset_id=await _file_dataset(session, file_id),
    )
    if filetype == "pdf":
        plain_replacements = {key: _FORMAT_TAG.sub("", value) for key, value in replacements.items()}
        return await asyncio.to_thread(write_pdf_overlay, data, layout, plain_replacements)
    if filetype == "docx":
        return await asyncio.to_thread(write_docx, data, replacements)
    return await asyncio.to_thread(write_office_zip, data, replacements, filetype=filetype)


async def _queue(session: "AsyncSession", dataset_id: str, filetype_groups: Sequence[str]) -> int:
    """Files with at least one chunk detected as another language (or not yet detected text in another script)."""
    enrichments = PostgresEnrichmentRepository(session=session)
    count = 0
    for group in filetype_groups:
        queue = (
            enrichments.queue_enrichments_by_filter
            if group in TEXT_NATIVE_GROUPS
            else enrichments.queue_files_with_text
        )
        count += await queue(dataset_id=dataset_id, enrichment_type=EnrichmentType.TRANSLATION, filetype_group=group)
    await session.commit()
    return count


async def _needs_translation(session: "AsyncSession", file_ids: list[str], target_language: str) -> set[str]:
    rows = await session.execute(
        sa_text(
            "SELECT DISTINCT file_id FROM chunk WHERE file_id = ANY(:f) AND NOT is_summary "
            "AND language IS NOT NULL AND language <> :target"
        ),
        {"f": file_ids, "target": target_language},
    )
    return set(rows.scalars())


async def translate_workflow(
    session: "AsyncSession",
    dataset_id: str,
    *,
    filetype_groups: Sequence[str] = DEFAULT_FILETYPE_GROUPS[EnrichmentType.TRANSLATION],
    target_language: str = DEFAULT_TARGET_LANGUAGE,
    concurrency: int = DEFAULT_CONCURRENCY,
    batch_size: int = 50,
    limit: int | None = None,
) -> dict[str, int]:
    """Translate a dataset's non-English text ahead of time (run `cipher detect-language` first).

    Files whose chunks are all English (or unknown) are completed without a model call. Segments
    already translated anywhere (another file, another dataset) cost nothing.
    """
    from pyprompt import PromptRunner, Settings

    runner = PromptRunner(Settings())
    enrichments = PostgresEnrichmentRepository(session=session)
    await _queue(session, dataset_id, filetype_groups)
    pending = dict(
        enrichment_type=EnrichmentType.TRANSLATION, enrichable_type=EnrichableType.FILE, dataset_id=dataset_id
    )
    total = await enrichments.count_pending(**pending)
    counts = {"files": 0, "files_translated": 0, "segments": 0, "model_calls": 0, "failed": 0}
    try:
        with tqdm(total=min(total, limit or total), desc="Translating", unit=" file") as progress:
            while limit is None or counts["files"] < limit:
                size = batch_size if limit is None else min(batch_size, limit - counts["files"])
                batch = await enrichments.get_pending_batch(batch_size=size, **pending)
                if not batch:
                    break
                ids = [item.enrichment.id for item in batch]
                await enrichments.mark_processing(enrichment_ids=ids)
                await session.commit()
                foreign = await _needs_translation(session, [item.resource["id"] for item in batch], target_language)
                failed: dict[str, Exception] = {}
                plans = {}
                for item in batch:
                    if item.resource["id"] in foreign and (plan := await _file_plan(session, item.resource["id"])):
                        plans[item.enrichment.id] = plan
                todo = [pair for plan in plans.values() for pair in plan.todo(target_language)]
                try:
                    _, calls = await translate_texts(
                        session,
                        runner,
                        todo,
                        target_language=target_language,
                        concurrency=concurrency,
                        dataset_id=dataset_id,
                    )
                except TranslationUnavailableError:
                    raise
                except Exception as exc:  # noqa: BLE001 -- a failed batch is retried on the next run
                    logger.warning(f"Translation batch failed: {exc}")
                    failed = {enrichment_id: exc for enrichment_id in plans}
                    calls = 0
                await session.commit()
                counts["files_translated"] += len(plans) - len(failed)
                counts["segments"] += 0 if failed else len(todo)
                counts["model_calls"] += calls
                await enrichments.mark_completed_batch([i for i in ids if i not in failed])
                await enrichments.mark_failed(failed)
                await session.commit()
                counts["files"] += len(batch)
                counts["failed"] += len(failed)
                progress.update(len(batch))
    finally:
        await runner.aclose()
    logger.success(f"Translations for dataset {dataset_id}: {counts}")
    return counts
