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
import hashlib
import json
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from io import BytesIO
from typing import TYPE_CHECKING, Any

from loguru import logger
from openai import APIConnectionError, AuthenticationError, NotFoundError
from pyselectors import protected_spans
from sqlalchemy import text as sa_text
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresExtractedTextRepository,
    PostgresTranslationRepository,
)
from cipher.orchestration.language import (
    ENGLISH,
    detect_language,
    detect_languages,
    language_name,
    needs_translation,
    reads_as_prose,
)
from cipher.orchestration.settings import settings
from cipher.schemas.content.document import DocumentMetadata
from cipher.schemas.content.layout import DocumentLayout
from cipher.schemas.content.translation import (
    DEFAULT_TARGET_LANGUAGE,
    ChunkTranslation,
    FilePage,
    TranslatedSegment,
    Translation,
    TranslationIssue,
    translation_id,
)
from cipher.schemas.ingestion.enrichment import (
    DEFAULT_FILETYPE_GROUPS,
    EnrichableType,
    EnrichmentType,
)
from cipher.schemas.interaction.llm import LLMProvider
from cipher.utils.uri import read_bytes, to_uri

if TYPE_CHECKING:
    from pyprompt import PromptRunner
    from sqlalchemy.ext.asyncio import AsyncSession

    from cipher.schemas.content.layout import DocumentLayout, Segment as LayoutSegment

MAX_SEGMENT_CHARS = 2000
DEFAULT_CONCURRENCY = 64
_PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n\s*")
_LINE_END = re.compile(r"\n")
_FORMAT_TAG = re.compile(r"</?s\d+>")
_SENTENCE_END = re.compile(r"(?<=[.!?。؟])\s+")


def _unavailable_message(runner: "PromptRunner", exc: Exception) -> str:
    from pyprompt.prompts.registry import TRANSLATE

    llm = runner.pack_llm(TRANSLATE)
    if llm.provider == LLMProvider.LOCAL and settings.llm_shares_gpu:
        return "Translation needs the assistant, which is off. Turn it on in Chat once processing has finished"
    if llm.provider == LLMProvider.LOCAL:
        return "The translation model isn't running -- start it with `pyvllm up translate` (analytics/pyvllm)"
    where = llm.base_url or llm.provider.value
    if isinstance(exc, AuthenticationError):
        return f"The translation API at {where} refused the key -- check PACK_LLMS__TRANSLATE__API_KEY"
    return f"The translation model {llm.model} at {where} can't be reached -- check PACK_LLMS__TRANSLATE__*"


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
    the review list reads. Commits what the caller wrote before calling the model; the caller commits the rest.

    Returns:
        The translations by id, and how many model calls were made.
    """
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
            except (APIConnectionError, AuthenticationError, NotFoundError) as exc:
                raise TranslationUnavailableError(_unavailable_message(runner, exc)) from exc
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

    await session.commit()  # hold no transaction while the model works
    made = await asyncio.gather(*(one(key, text, language) for key, (text, language) in missing.items()))
    await repository.store(made)
    await repository.record({key: text for key, (text, _) in wanted.items()}, dataset_id=dataset_id)
    return found | {translation.id: translation for translation in made}, len(made)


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


async def _hit_plan(segments: list[Segment], *, in_english: list[bool], candidates: set[str]) -> _Plan:
    """Languages of search hits' segments.

    A hit labelled English can still hold a paragraph in another language (a French notice under an
    English email); it is found among all languages and kept only if it reads as prose in it.
    """

    def languages() -> list[str | None]:
        foreign = [segment for segment, english in zip(segments, in_english, strict=True) if not english]
        english = [segment for segment, english in zip(segments, in_english, strict=True) if english]
        found_foreign = iter(_languages(foreign, candidates) if foreign else [])
        found_english = iter(_languages(english, set()) if english else [])
        out = []
        for segment, is_english in zip(segments, in_english, strict=True):
            if not is_english:
                out.append(next(found_foreign))
                continue
            language = next(found_english)
            out.append(language if language in (None, ENGLISH) or reads_as_prose(segment.text, language) else ENGLISH)
        return out

    return _Plan(segments=segments, languages=await asyncio.to_thread(languages))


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
    scope = " AND c.dataset_ids && cast(:datasets AS text[])" if dataset_ids is not None else ""
    rows = (
        await session.execute(
            sa_text(
                "SELECT c.id, c.dataset_ids, c.start_offset, c.end_offset, c.text, c.language, e.content "
                "FROM chunk c LEFT JOIN extracted_text e ON e.id = c.text_id "
                f"WHERE c.id = ANY(:ids) AND NOT c.is_summary{scope}"
            ),
            {"ids": list(chunk_ids), **({"datasets": dataset_ids} if dataset_ids is not None else {})},
        )
    ).all()
    # Whole paragraphs of the file's text, so a hit shares its translations with the file view and `cipher translate`.
    sources: dict[str, tuple[str, int, int]] = {
        row.id: (row.content, row.start_offset, row.end_offset)
        if row.content and row.content[row.start_offset : row.end_offset] == row.text
        else (row.text, 0, len(row.text))
        for row in rows
    }
    segments_by_chunk = {
        chunk_id: segment_text(text, start=start, end=end) for chunk_id, (text, start, end) in sources.items()
    }
    in_english = [row.language == ENGLISH for row in rows for _ in segments_by_chunk[row.id]]
    plan = await _hit_plan(
        [segment for segments in segments_by_chunk.values() for segment in segments],
        in_english=in_english,
        candidates={row.language for row in rows if row.language and row.language != ENGLISH},
    )
    translations, _ = await translate_texts(
        session, runner, plan.todo(target_language), target_language=target_language, concurrency=concurrency
    )
    translated = plan.fill(translations, target_language)
    repository = PostgresTranslationRepository(session=session)
    out, english, cursor = [], [], 0
    for row in rows:
        mine = translated[cursor : cursor + len(segments_by_chunk[row.id])]
        cursor += len(mine)
        used = [segment.translation.id for segment in mine if segment.translation]
        originals = {segment.translation.id: segment.text for segment in mine if segment.translation}
        for dataset_id in row.dataset_ids or [None]:  # a shared text's translations serve each dataset holding it
            await repository.record(originals, dataset_id=dataset_id)
        text, start, end = sources[row.id]
        if mine:
            start, end = min(start, mine[0].start_offset), max(end, mine[-1].end_offset)
        chunk = ChunkTranslation(
            chunk_id=row.id,
            language=row.language,
            text_translated=assemble(text[start:end], mine, offset=start),
            segments=mine,
        )
        out.append(chunk)
        english.append((row.id, chunk.text_translated if used else None, used))
    # A copy on the chunk, so keyword search finds it by its English (the passages stay the source).
    await repository.write_chunk_english(english)
    order = {chunk_id: index for index, chunk_id in enumerate(chunk_ids)}
    return sorted(out, key=lambda chunk: order.get(chunk.chunk_id, len(order)))


async def _file_languages(session: "AsyncSession", file_id: str) -> set[str]:
    rows = await session.execute(
        sa_text(
            "SELECT DISTINCT c.language FROM file f JOIN chunk c ON c.text_id = f.text_id "
            "WHERE f.id = :f AND c.language IS NOT NULL AND NOT c.is_summary"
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
    segments = segment_text(extracted.content)
    languages = await _file_languages(session, file_id) - {ENGLISH}
    if not languages:  # an English file: only paragraphs that read as prose in another language
        return await _hit_plan(segments, in_english=[True] * len(segments), candidates=set())
    return await _plan(segments, languages | {ENGLISH})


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


async def _segment_replacements(
    session: "AsyncSession",
    runner: "PromptRunner",
    segments: Sequence["LayoutSegment"],
    *,
    target_language: str,
    concurrency: int,
    dataset_id: str | None,
) -> dict[str, str]:
    """Segment id -> translated text, each segment on its own, for those not in `target_language`."""
    plain = [_FORMAT_TAG.sub("", segment.text) for segment in segments]
    languages = await asyncio.to_thread(detect_languages, plain)
    wanted = {
        segment.id: (segment.text, language)
        for segment, text, language in zip(segments, plain, languages, strict=True)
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
    return {
        segment_id: translations[key].text_translated
        for segment_id, (text, _) in wanted.items()
        if (key := translation_id(text, target_language=target_language)) in translations
    }


_LABEL_ID = re.compile(r"^(page\d+)#ocr(\d+)l\d+$")


_NUMBERED_LINE = re.compile(r"^\s*(\d+)[.)]\s*(.*)$", re.MULTILINE)


def _numbered_english(sources: list[str], english: str) -> list[str | None]:
    """Each label's English from the model's numbered list; None for a number it left out.

    A wrapped label's phrase given on both of its lines is kept on the first and the second left empty.
    """
    numbered = dict(_NUMBERED_LINE.findall(english))
    found: list[str | None] = []
    for number, source in enumerate(sources, 1):
        line = numbered.get(str(number), "").strip() or None
        repeated = number > 1 and line and found[-1] and line.casefold() == found[-1].casefold()
        found.append("" if repeated and source != sources[number - 2] else line)
    return found


def _label_groups(layout: "DocumentLayout", *, whole_page: bool) -> list[list[str]]:
    """Ids of a diagram's labels to translate together: per page for an image, per OCR block in a PDF.

    An image's other short OCR segments (a one-line label block) join its page's group too.
    """
    from pyparse.layout.image import MAX_LABEL_CHARS

    groups: dict[str, list[str]] = {}
    for segment in layout.segments:
        if "#ocr" not in segment.id:
            continue
        label = _LABEL_ID.match(segment.id)
        if whole_page and len(segment.text) <= MAX_LABEL_CHARS:
            groups.setdefault(segment.id.split("#", 1)[0], []).append(segment.id)
        elif label:
            groups.setdefault(f"{label.group(1)}#{label.group(2)}", []).append(segment.id)
    return [ids for ids in groups.values() if len(ids) > 1]


async def _layout_replacements(
    session: "AsyncSession",
    runner: "PromptRunner",
    layout: "DocumentLayout",
    *,
    target_language: str,
    concurrency: int,
    dataset_id: str | None,
    groups: Sequence[Sequence[str]] = (),
) -> dict[str, str]:
    """Segment id -> translated text, for the layout's segments that aren't in `target_language`.

    Each of `groups` (a diagram's labels) goes to the model as one numbered list, a label per line, so
    short labels are translated with the rest of the diagram as context (and a label wrapped over two
    lines reads as one phrase); the English is matched back by number. A label missing from the English
    falls back to being translated alone.
    """
    by_id = {segment.id: segment for segment in layout.segments}
    grouped = {segment_id for group in groups for segment_id in group}
    options: dict[str, Any] = dict(target_language=target_language, concurrency=concurrency, dataset_id=dataset_id)
    replacements = await _segment_replacements(
        session, runner, [segment for segment in layout.segments if segment.id not in grouped], **options
    )
    if not groups:
        return replacements
    joined = [
        "\n".join(f"{number}. {by_id[segment_id].text.strip()}" for number, segment_id in enumerate(group, 1))
        for group in groups
    ]
    languages = await asyncio.to_thread(detect_languages, joined)
    wanted = [
        (group, text, language)
        for group, text, language in zip(groups, joined, languages, strict=True)
        if needs_translation(text, language, target_language=target_language)
    ]
    translations, _ = await translate_texts(
        session, runner, [(text, language) for _, text, language in wanted], **options
    )
    leftovers = []
    for group, text, _ in wanted:
        found = translations.get(translation_id(text, target_language=target_language))
        sources = [by_id[segment_id].text for segment_id in group]
        for segment_id, english in zip(
            group, _numbered_english(sources, found.text_translated if found else ""), strict=True
        ):
            if english is None:
                leftovers.append(by_id[segment_id])
            else:
                replacements[segment_id] = english
    if leftovers:
        replacements |= await _segment_replacements(session, runner, leftovers, **options)
    return replacements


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


def _pdf_page_sizes(data: bytes, pages: set[int]) -> dict[int, tuple[float, float]]:
    import pdfplumber

    with pdfplumber.open(BytesIO(data)) as pdf:
        return {
            number: (float(page.width), float(page.height))
            for number, page in enumerate(pdf.pages, 1)
            if number in pages
        }


def _image_size(data: bytes) -> tuple[float, float]:
    from PIL import Image

    with Image.open(BytesIO(data)) as image:
        return float(image.width), float(image.height)


def _build_key(
    data: bytes,
    *,
    filetype: str,
    target_language: str,
    replacements: dict[str, str],
    layout: "DocumentLayout",
    pages: Collection[int] | None,
) -> str:
    """Names a built file by everything it's made of: the source bytes, the English of every block and where it goes."""
    boxes = [(segment.id, segment.anchor.bbox) for segment in layout.segments if segment.anchor.bbox]
    content = json.dumps(
        [
            filetype,
            target_language,
            hashlib.sha256(data).hexdigest(),
            sorted(replacements.items()),
            boxes,
            sorted(set(pages)) if pages is not None else None,
        ]
    )
    return hashlib.sha256(content.encode()).hexdigest()


async def _file_layout(
    session: "AsyncSession", data: bytes, *, filetype: str, file_id: str | None, pages: Collection[int] | None
) -> "DocumentLayout | None":
    """The file's text blocks (only `pages` of a PDF, when given); None for formats that can't be rewritten."""
    from pyparse.layout import (
        IMAGE_FILETYPES,
        LAYOUT_FILETYPES,
        blocks_to_segments,
        read_docx,
        read_office_zip,
        read_pdf,
    )

    if filetype not in LAYOUT_FILETYPES | IMAGE_FILETYPES:
        return None
    extracted = await PostgresExtractedTextRepository(session=session).get_by_file_id(file_id) if file_id else None
    blocks = (extracted.layout or []) if extracted else []
    if filetype in IMAGE_FILETYPES:
        if not blocks:
            return None
        size = await asyncio.to_thread(_image_size, data)
        return DocumentLayout(filetype=filetype, segments=blocks_to_segments(blocks, page_sizes={1: size}))
    if filetype == "pdf":
        metadata = extracted.metadata if extracted and isinstance(extracted.metadata, DocumentMetadata) else None
        ocr_pages = set(metadata.ocr_pages or []) if metadata else set()
        layout = await asyncio.to_thread(read_pdf, data, skip_pages=ocr_pages, pages=pages)
        wanted = ocr_pages if pages is None else ocr_pages & set(pages)
        if ocr_blocks := [block for block in blocks if block.page in wanted]:
            sizes = await asyncio.to_thread(_pdf_page_sizes, data, wanted)
            layout.segments += blocks_to_segments(ocr_blocks, page_sizes=sizes)
        return layout
    if filetype == "docx":
        return await asyncio.to_thread(read_docx, data)
    return await asyncio.to_thread(read_office_zip, data, filetype=filetype)


async def _file_replacements(
    session: "AsyncSession",
    runner: "PromptRunner",
    layout: "DocumentLayout",
    *,
    filetype: str,
    file_id: str | None,
    target_language: str,
    concurrency: int,
) -> dict[str, str]:
    from pyparse.layout import IMAGE_FILETYPES

    return await _layout_replacements(
        session,
        runner,
        layout,
        target_language=target_language,
        concurrency=concurrency,
        dataset_id=await _file_dataset(session, file_id),
        groups=_label_groups(layout, whole_page=filetype in IMAGE_FILETYPES),
    )


async def translated_document(
    session: "AsyncSession",
    runner: "PromptRunner",
    data: bytes,
    *,
    filetype: str,
    file_id: str | None = None,
    target_language: str = DEFAULT_TARGET_LANGUAGE,
    concurrency: int = DEFAULT_CONCURRENCY,
    cache_uri: str | None = None,
    pages: Collection[int] | None = None,
) -> bytes | None:
    """The file itself with its text translated in place; None for formats that can't be rewritten.

    Word, PowerPoint and Excel files are rewritten (formatting kept). PDFs get an English layer over the
    original pages: text-layer blocks are read from the file, OCR'd pages (`file_id`'s `ocr_pages`) use the
    blocks OCR stored (`ExtractedText.layout`; none with an engine that reports no positions). With
    `pages`, a PDF is translated and built for those pages only, as a PDF of its own (the viewer shows
    a page at a time, so a 100-page report costs one page of model calls, not 100). Images get English
    drawn over their OCR blocks, diagram labels line by line.

    Reads the file's own structure (pyparse `layout`), not its extracted text, so paragraphs, table cells,
    headers and inline formatting land where they were. With `cache_uri` (a folder or bucket prefix), a
    built file is kept under a key made of the source and the English of every block, so it is built once
    and again only after a correction changes its English. Building never calls the model for text
    translated before.
    """
    from pyparse.layout import IMAGE_FILETYPES, write_docx, write_image_overlay, write_office_zip, write_pdf_overlay

    pages = pages if filetype == "pdf" else None
    if pages:
        from pyparse.layout import pdf_page_count

        count = await asyncio.to_thread(pdf_page_count, data)
        if past := [page for page in pages if not 1 <= page <= count]:
            raise ValueError(f"Page {past[0]} is past the end of this {count}-page PDF")
    layout = await _file_layout(session, data, filetype=filetype, file_id=file_id, pages=pages)
    if layout is None:
        return None
    replacements = await _file_replacements(
        session,
        runner,
        layout,
        filetype=filetype,
        file_id=file_id,
        target_language=target_language,
        concurrency=concurrency,
    )
    cached = None
    if cache_uri:
        key = _build_key(
            data,
            filetype=filetype,
            target_language=target_language,
            replacements=replacements,
            layout=layout,
            pages=pages,
        )
        cached = to_uri(cache_uri) / f"{key}.{filetype}"
        if await asyncio.to_thread(cached.exists):
            return await asyncio.to_thread(cached.read_bytes)
    plain = {segment_id: _FORMAT_TAG.sub("", text) for segment_id, text in replacements.items()}
    if filetype in IMAGE_FILETYPES:
        built = await asyncio.to_thread(write_image_overlay, data, layout, plain)
    elif filetype == "pdf":
        built = await asyncio.to_thread(write_pdf_overlay, data, layout, plain, pages=pages)
    elif filetype == "docx":
        built = await asyncio.to_thread(write_docx, data, replacements)
    else:
        built = await asyncio.to_thread(write_office_zip, data, replacements, filetype=filetype)
    if cached is not None:
        await asyncio.to_thread(cached.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(cached.write_bytes, built)
    return built


async def translate_file_pages(
    session: "AsyncSession",
    runner: "PromptRunner",
    data: bytes,
    *,
    filetype: str,
    file_id: str,
    target_language: str = DEFAULT_TARGET_LANGUAGE,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> int:
    """Translate every block of the file's English view now, so opening any page later needs no model call.

    Returns:
        How many blocks the file has (0 for formats with no English view).
    """
    layout = await _file_layout(session, data, filetype=filetype, file_id=file_id, pages=None)
    if layout is None:
        return 0
    await _file_replacements(
        session,
        runner,
        layout,
        filetype=filetype,
        file_id=file_id,
        target_language=target_language,
        concurrency=concurrency,
    )
    return len(layout.segments)


_WORD = re.compile(r"\w{3,}")
# The start of a passage decides its page: a chunk that runs onto the next page opens where it begins.
PAGE_MATCH_CHARS = 300


async def page_at_offset(session: "AsyncSession", data: bytes, *, file_id: str, offset: int) -> FilePage:
    """The PDF page a passage of the file's extracted text (starting at `offset`) is on.

    Exact where extraction recorded page spans (OCR'd files, the kreuzberg chunker); otherwise the page
    whose text layer shares the most words with the passage. Page 1 when nothing matches.

    Raises:
        ValueError: The PDF can't be opened page by page (damaged, or a password needed).
    """
    from pyparse.layout import pdf_page_count, pdf_page_texts

    extracted = await PostgresExtractedTextRepository(session=session).get_by_file_id(file_id)
    try:
        page_count = await asyncio.to_thread(pdf_page_count, data)
    except Exception as exc:  # noqa: BLE001 -- pdfium's error type is internal
        raise ValueError(f"This PDF can't be opened page by page: {exc}") from exc
    if extracted is None:
        return FilePage(page=1, page_count=page_count)
    for span in extracted.prechunked or []:
        if span.first_page and span.start_offset <= offset < span.end_offset:
            return FilePage(page=min(span.first_page, page_count), page_count=page_count)
    words = set(_WORD.findall(extracted.content[offset : offset + PAGE_MATCH_CHARS].casefold()))
    if not words:
        return FilePage(page=1, page_count=page_count)
    texts = await asyncio.to_thread(pdf_page_texts, data)
    shared = [len(words & set(_WORD.findall(text.casefold()))) for text in texts]
    best = max(range(len(shared)), key=shared.__getitem__, default=0)
    return FilePage(page=best + 1 if shared and shared[best] else 1, page_count=page_count)


async def _translate_pages(
    session: "AsyncSession", runner: "PromptRunner", resource: dict, *, target_language: str, concurrency: int
) -> int:
    """A file's English view translated page by page now; a file that can't be read is logged and skipped."""
    try:
        data = await asyncio.to_thread(read_bytes, resource["uri"])
        return await translate_file_pages(
            session,
            runner,
            data,
            filetype=resource["filetype"],
            file_id=resource["id"],
            target_language=target_language,
            concurrency=concurrency,
        )
    except TranslationUnavailableError:
        raise
    except Exception as exc:  # noqa: BLE001 -- its pages are translated when opened instead
        logger.warning(f"Pages of {resource.get('filename', resource['id'])} not translated ahead: {exc}")
        return 0


async def _queue(session: "AsyncSession", dataset_id: str, filetype_groups: Sequence[str]) -> int:
    """Files with at least one chunk detected as another language (or not yet detected text in another script)."""
    enrichments = PostgresEnrichmentRepository(session=session)
    count = 0
    for group in filetype_groups:
        queue = enrichments.queue_text_readers
        count += await queue(dataset_id=dataset_id, enrichment_type=EnrichmentType.TRANSLATION, filetype_group=group)
    await session.commit()
    return count


async def _needs_translation(session: "AsyncSession", file_ids: list[str], target_language: str) -> set[str]:
    rows = await session.execute(
        sa_text(
            "SELECT DISTINCT f.id FROM file f JOIN chunk c ON c.text_id = f.text_id WHERE f.id = ANY(:f) "
            "AND NOT c.is_summary AND c.language IS NOT NULL AND c.language <> :target"
        ),
        {"f": file_ids, "target": target_language},
    )
    return set(rows.scalars())


async def _write_files_chunk_english(
    session: "AsyncSession", runner: "PromptRunner", file_ids: list[str], *, target_language: str
) -> None:
    """Give every chunk of these (just translated) files' texts its English, for keyword search; no model calls."""
    rows = await session.execute(
        sa_text(
            "SELECT DISTINCT c.id FROM file f JOIN chunk c ON c.text_id = f.text_id "
            "WHERE f.id = ANY(:files) AND NOT c.is_summary"
        ),
        {"files": file_ids},
    )
    chunk_ids = [row[0] for row in rows]
    for start in range(0, len(chunk_ids), 200):
        await translate_chunks(session, runner, chunk_ids[start : start + 200], target_language=target_language)


async def rewrite_chunk_english(
    session: "AsyncSession",
    runner: "PromptRunner",
    translation_id: str,
    *,
    target_language: str = DEFAULT_TARGET_LANGUAGE,
) -> int:
    """After a correction: rebuild the English of every chunk holding that passage. Returns how many."""
    chunk_ids = await PostgresTranslationRepository(session=session).chunks_holding(translation_id)
    for start in range(0, len(chunk_ids), 200):
        await translate_chunks(session, runner, chunk_ids[start : start + 200], target_language=target_language)
    return len(chunk_ids)


async def translate_workflow(
    session: "AsyncSession",
    dataset_id: str,
    *,
    filetype_groups: Sequence[str] = DEFAULT_FILETYPE_GROUPS[EnrichmentType.TRANSLATION],
    target_language: str = DEFAULT_TARGET_LANGUAGE,
    concurrency: int = DEFAULT_CONCURRENCY,
    batch_size: int = 50,
    limit: int | None = None,
    all_pages: bool = False,
) -> dict[str, int]:
    """Translate a dataset's non-English text ahead of time (run `cipher detect-language` first).

    Files whose chunks are all English (or unknown) are completed without a model call. Segments
    already translated anywhere (another file, another dataset) cost nothing. With `all_pages`, every
    page of each PDF / Word / PowerPoint / Excel file and image is translated for its English view too
    (otherwise a page is translated when it is first opened) -- worth it for a small dataset or idle GPUs.
    """
    from pyprompt import PromptRunner, Settings

    runner = PromptRunner(Settings())
    enrichments = PostgresEnrichmentRepository(session=session)
    await _queue(session, dataset_id, filetype_groups)
    pending: dict[str, Any] = dict(
        enrichment_type=EnrichmentType.TRANSLATION, enrichable_type=EnrichableType.FILE, dataset_id=dataset_id
    )
    total = await enrichments.count_pending(**pending)
    counts = {"files": 0, "files_translated": 0, "segments": 0, "model_calls": 0, "failed": 0, "page_blocks": 0}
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
                failed: dict[str, str | BaseException] = {}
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
                if not failed and plans:
                    done = [item.resource["id"] for item in batch if item.enrichment.id in plans]
                    await _write_files_chunk_english(session, runner, done, target_language=target_language)
                    if all_pages:
                        for item in batch:
                            if item.enrichment.id in plans:
                                counts["page_blocks"] += await _translate_pages(
                                    session,
                                    runner,
                                    item.resource,
                                    target_language=target_language,
                                    concurrency=concurrency,
                                )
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
