"""Correct a file's extracted text (OCR mistakes), for every copy and dataset holding it.

A text is stored once (`file.text_id`) and its chunks and text mentions are shared by every
copy, so a correction rewrites that one text, in place: its id stays, so nothing loses its anchor.
A correction only moves what points into the text (`TextCorrection`); nothing is
re-run unless the admin asks for it:

- mentions on untouched text keep their place at new offsets, re-checked against the new text;
- a mention whose words were corrected takes the new spelling (its entity link is cleared
  when that changes its name key); one whose words are gone is deleted (both listed by the dry run);
- prechunked page spans and search chunks keep their ids and embeddings, with offsets and
  text carried across (so keyword search and highlighting see the new text);
- `rerun` picks steps that already read the old text to redo (`restage`): text embedding
  is rebuilt now, the others are cleared and put back to pending.

Refused (nothing written) while a step that reads the text is running on these files.
All in one transaction. The text is flagged `is_content_corrected`, so no pipeline
re-run overwrites it.
"""

from collections.abc import Awaitable, Callable
from copy import deepcopy
from typing import TYPE_CHECKING

from pyselectors.normalize import normalize_selector
from sqlalchemy import delete, select, text, update

from cipher.datastores.postgres.repositories import (
    PostgresEntityRepository,
    PostgresExtractedTextRepository,
    PostgresFileRepository,
)
from cipher.datastores.postgres.repositories.chunk_retrieval import PostgresChunkRetrievalRepository
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.tables.extracted_text import ExtractedTextTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.utils import normalize_name
from cipher.orchestration.embed_text import _build_chunk, _spans_for
from cipher.orchestration.extract_documents import DEFAULT_CHUNK_SIZE
from cipher.orchestration.extract_entities import _context
from cipher.orchestration.restage import REBUILT_IN_PLACE, restage_text_readers, text_change_impact
from cipher.schemas._base.common import ModelTagType
from cipher.schemas._base.detection import BoundingBox
from cipher.schemas.content.document import DocumentMetadata
from cipher.schemas.content.extraction import ExtractedText, ExtractedTextCreate, PrechunkedSpan, TextExtractor
from cipher.schemas.content.layout import PageBlock, TextLine
from cipher.schemas.content.text_correction import (
    CorrectedMention,
    SpanFate,
    TextCorrection,
    TextCorrectionSummary,
)
from cipher.schemas.graph.mention import MentionedType
from cipher.schemas.graph.ontology import SelectorType
from cipher.schemas.ingestion.enrichment import EnrichmentType
from cipher.schemas.interaction.tag import HAS_TEXT_TAG, TagSource, TagTargetType

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from cipher.datastores.base.retrieval import ChunkRetrievalRepository
    from cipher.schemas.content.search import TextChunk

EmbedPassages = Callable[[list[str]], Awaitable[list[list[float]]]]


def normalized_value_for(*, surface_text: str, selector_type: SelectorType | None) -> str:
    """The name-group / selector key a mention's text joins -- the same folding the extractors apply."""
    if selector_type is not None:
        value, _ = normalize_selector(selector_type, surface_text)
        return value or surface_text.strip()
    return normalize_name(surface_text)


def _carry_piece(correction: TextCorrection, start: int, end: int) -> tuple[int, int]:
    """Carry one of a text's consecutive pieces (page, chunk): text inserted at a boundary joins the earlier one."""
    new_start, _ = correction.map_position(start, bias="left" if start == 0 else "right")
    new_end, _ = correction.map_position(end, bias="right")
    return new_start, new_end


def _carry_prechunked(correction: TextCorrection, spans: list[PrechunkedSpan] | None) -> list[PrechunkedSpan] | None:
    if not spans:
        return spans
    carried = []
    for span in spans:
        start, end = _carry_piece(correction, span.start_offset, span.end_offset)
        carried.append(
            span.model_copy(update={"start_offset": start, "end_offset": end, "content": correction.new[start:end]})
        )
    return carried


def _carry_layout(correction: TextCorrection, blocks: list[PageBlock] | None) -> list[PageBlock] | None:
    """OCR blocks with their offsets moved; a block whose words changed takes the new text and is marked corrected."""
    if not blocks:
        return blocks
    carried = []
    for block in blocks:
        if block.start_offset is None or block.end_offset is None:
            carried.append(block)
            continue
        start, end = _carry_piece(correction, block.start_offset, block.end_offset)
        text = correction.new[start:end]
        changed = " ".join(text.split()) != " ".join(block.text.split())
        carried.append(
            block.model_copy(
                update={
                    "start_offset": start,
                    "end_offset": end,
                    **({"text": text, "is_corrected": True} if changed else {}),
                }
            )
        )
    return carried


def _label(row: MentionTable) -> str:
    return str(row.selector_type or row.entity_type or "mention")


async def correct_text(
    session: "AsyncSession",
    *,
    file_id: str,
    content: str,
    corrected_by: str,
    chunk_store: "ChunkRetrievalRepository",
    rerun: list[EnrichmentType] | None = None,
    embed: EmbedPassages | None = None,
    tokenizer=None,
    dry_run: bool = False,
    layout: list[PageBlock] | None = None,
) -> TextCorrectionSummary:
    """Replace `file_id`'s text (shared by every copy) with `content`. See the module docstring.

    `chunk_store` must be bound to `session`; `embed`/`tokenizer` are only needed to re-run text
    embedding. `layout` is the new text's OCR blocks when the caller placed them (a block added or
    removed); otherwise the old blocks are carried across. Raises `ValueError` when `rerun` names a
    step that can't be redone on these files.
    """
    text_repo = PostgresExtractedTextRepository(session=session)
    edited = await text_repo.get_by_file_id(file_id)
    if edited is None or edited.content == content:
        return TextCorrectionSummary(file_count=0, kept_count=0)
    copy_ids = await text_repo.get_copies(edited.id)
    file = await PostgresFileRepository(session=session).get_file_by_id(file_id=file_id)
    if file is None:
        raise ValueError(f"No file {file_id}")
    summary = TextCorrectionSummary(file_count=len(copy_ids), kept_count=0)
    impact = await text_change_impact(session, file_ids=copy_ids)
    summary.rerunnable, summary.running = impact.rerunnable, impact.running
    rerun = list(dict.fromkeys(rerun or []))
    if unknown := [step for step in rerun if step not in impact.rerunnable]:
        raise ValueError(f"Can't re-run on these files: {', '.join(unknown)}")
    if EnrichmentType.TEXT_EMBEDDING in rerun and (embed is None or tokenizer is None):
        raise ValueError("Re-running text embedding needs the embedding model")

    correction = TextCorrection(edited.content, content)
    rows = (
        (
            await session.execute(
                select(MentionTable).where(
                    MentionTable.mentioned_type == MentionedType.EXTRACTED_TEXT,
                    MentionTable.mentioned_id == edited.id,
                    MentionTable.start_offset.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    updates: list[dict] = []
    deletes: list[str] = []
    for row in rows:
        if row.start_offset is None or row.end_offset is None:
            continue
        move = correction.remap_span(row.start_offset, row.end_offset)
        if move.fate in (SpanFate.MOVED, SpanFate.RELOCATED):
            summary.kept_count += 1
            updates.append({"id": row.id, "start_offset": move.start, "end_offset": move.end})
        elif move.fate == SpanFate.EDITED:
            surface = content[move.start : move.end]
            value = normalized_value_for(surface_text=surface, selector_type=row.selector_type)
            summary.renamed.append(
                CorrectedMention(
                    mention_id=row.id, label=_label(row), surface_text=row.surface_text, new_surface_text=surface
                )
            )
            patch = {"id": row.id, "start_offset": move.start, "end_offset": move.end, "surface_text": surface}
            if value != row.normalized_value:
                patch |= {"normalized_value": value, "entity_id": None}
            updates.append(patch)
        else:
            deletes.append(row.id)
            summary.lost.append(CorrectedMention(mention_id=row.id, label=_label(row), surface_text=row.surface_text))

    summary.corrected_ranges = correction.changed_ranges(edited.corrected_ranges)
    new_text = edited.model_copy(
        update={
            "content": content,
            "prechunked": _carry_prechunked(correction, edited.prechunked),
            "layout": layout if layout is not None else _carry_layout(correction, edited.layout),
            "is_content_corrected": True,
            "content_corrected_by": corrected_by,
            "corrected_ranges": summary.corrected_ranges,
        }
    )
    if dry_run or impact.running:
        return summary

    # The text keeps its id (sha256 of the content it was first stored with), so nothing loses its anchor.
    await session.execute(
        update(ExtractedTextTable)
        .where(ExtractedTextTable.id == edited.id)
        .values(
            content=content,
            prechunked=[span.model_dump(mode="json") for span in new_text.prechunked] if new_text.prechunked else None,
            layout=[block.model_dump(mode="json") for block in new_text.layout] if new_text.layout else None,
            is_content_corrected=True,
            content_corrected_by=corrected_by,
            corrected_ranges=[list(r) for r in new_text.corrected_ranges or []],
        )
    )
    if deletes:
        await session.execute(delete(MentionTable).where(MentionTable.id.in_(deletes)))
    for patch in updates:
        mention_id = patch.pop("id")
        patch["context"] = _context(content, patch["start_offset"], patch["end_offset"])
        patch["chunk_id"] = None
        await session.execute(update(MentionTable).where(MentionTable.id == mention_id).values(**patch))

    if EnrichmentType.TEXT_EMBEDDING in rerun and embed is not None:
        summary.chunk_count = await _rebuild_chunks(
            session,
            chunk_store,
            text=new_text,
            filetype_group=file.filetype_group,
            embed=embed,
            tokenizer=tokenizer,
        )
    elif not has_text(content):
        await PostgresChunkRetrievalRepository(session=session).delete_by_text_ids([edited.id])
    else:
        summary.chunk_count = await _carry_chunks(session, text_id=edited.id, correction=correction)
    await _assign_chunks(session, text_id=edited.id)
    if has_text(edited.content) != has_text(content):
        await _label_has_text(session, file_ids=copy_ids, has=has_text(content), labelled_by=corrected_by)
    await restage_text_readers(
        session,
        file_ids=copy_ids,
        sha256s=[file.sha256],
        steps=[step for step in rerun if step not in REBUILT_IN_PLACE],
    )
    if deletes:
        entity_repo = PostgresEntityRepository(session=session)
        datasets = await session.scalars(select(FileTable.dataset_id).where(FileTable.id.in_(copy_ids)).distinct())
        for dataset_id in datasets.all():
            await entity_repo.delete_empty_provisional(dataset_id)
    await session.commit()
    summary.rerun = rerun
    summary.is_saved = True
    return summary


def has_text(content: str) -> bool:
    """Whether a text holds anything to read (a letter or digit)."""
    return any(ch.isalnum() for ch in content)


async def _label_has_text(session: "AsyncSession", *, file_ids: list[str], has: bool, labelled_by: str) -> None:
    """The analyst's `has_text` label on these files' content: their correction emptied the text, or filled it."""
    sha256s = await session.scalars(select(FileTable.sha256).where(FileTable.id.in_(file_ids)).distinct())
    await PostgresTagRepository(session=session).label(
        target_type=TagTargetType.CONTENT,
        target_ids=list(sha256s.all()),
        tag=HAS_TEXT_TAG,
        label=ModelTagType.POSITIVE if has else ModelTagType.NEGATIVE,
        source=TagSource.user(labelled_by),
        commit=False,
    )


async def _carry_chunks(session: "AsyncSession", *, text_id: str, correction: TextCorrection) -> int:
    """Move the text's search chunks onto the new text in place: same ids and embeddings, new offsets and text."""
    rows = (
        await session.execute(
            text("SELECT id, start_offset, end_offset FROM chunk WHERE text_id = :t AND NOT is_summary"),
            {"t": text_id},
        )
    ).all()
    for row in rows:
        start, end = _carry_piece(correction, row.start_offset, row.end_offset)
        await session.execute(
            text(
                "UPDATE chunk SET start_offset = :start, end_offset = :end, text = :text, "
                "text_tsv = CASE WHEN text_tsv IS NULL THEN NULL ELSE to_tsvector('simple', :text) END "
                "WHERE id = :id"
            ),
            {"id": row.id, "start": start, "end": end, "text": correction.new[start:end]},
        )
    return len(rows)


async def _rebuild_chunks(
    session: "AsyncSession",
    chunk_store: "ChunkRetrievalRepository",
    *,
    text: ExtractedText,
    filetype_group: str,
    embed: EmbedPassages,
    tokenizer,  # noqa: ANN001 -- a Hugging Face tokenizer
) -> int:
    """Re-split and re-embed the new text once (it is shared by every copy), if it had chunks."""
    from clir.utils.text_chunk import PlainTextChunker

    if not await chunk_store.spans_for_file(text.file_id):
        return 0
    chunker = PlainTextChunker(tokenizer=deepcopy(tokenizer), chunk_size=DEFAULT_CHUNK_SIZE)
    spans = _spans_for(text, chunker)
    embeddings = await embed([span["content"] for span in spans]) if spans else []
    chunks: list[TextChunk] = [
        _build_chunk(extracted=text, filetype_group=filetype_group, span=span, chunk_index=index, embedding=embedding)
        for index, (span, embedding) in enumerate(zip(spans, embeddings, strict=True))
    ]
    writer = PostgresChunkRetrievalRepository(session=session)  # chunks are always written to Postgres
    await writer.delete_by_text_ids([text.id])
    await writer.bulk_index(chunks)
    return len(spans)


async def _assign_chunks(session: "AsyncSession", *, text_id: str) -> None:
    """Point the text's span mentions at the chunk holding their start offset."""
    await session.execute(
        text(
            "UPDATE mention m SET chunk_id = c.id FROM chunk c "
            "WHERE m.mentioned_type = 'EXTRACTED_TEXT' AND m.mentioned_id = :t AND c.text_id = :t "
            "AND m.start_offset IS NOT NULL AND NOT c.is_summary "
            "AND m.start_offset >= c.start_offset AND m.start_offset < c.end_offset"
        ),
        {"t": text_id},
    )


def _moved_box(box: BoundingBox, *, old: BoundingBox, new: BoundingBox) -> BoundingBox:
    """`box` (inside `old`) at the same relative place inside `new`."""
    width_ratio = (new.xmax - new.xmin) / max(old.xmax - old.xmin, 1e-9)
    height_ratio = (new.ymax - new.ymin) / max(old.ymax - old.ymin, 1e-9)
    return BoundingBox(
        xmin=new.xmin + (box.xmin - old.xmin) * width_ratio,
        ymin=new.ymin + (box.ymin - old.ymin) * height_ratio,
        xmax=new.xmin + (box.xmax - old.xmin) * width_ratio,
        ymax=new.ymin + (box.ymax - old.ymin) * height_ratio,
    )


def move_block(block: PageBlock, box: BoundingBox) -> PageBlock:
    """The block with a corrected box, its lines moved and scaled along with it."""
    lines = [line.model_copy(update={"box": _moved_box(line.box, old=block.box, new=box)}) for line in block.lines]
    return block.model_copy(update={"box": box, "lines": lines, "is_corrected": True})


def _check_box(box: BoundingBox) -> None:
    if not (0 <= box.xmin < box.xmax <= 1 and 0 <= box.ymin < box.ymax <= 1):
        raise ValueError("The box must lie inside the page (0-1) with a positive width and height")


async def _text_with_block(session: "AsyncSession", *, file_id: str, index: int) -> ExtractedText:
    text = await PostgresExtractedTextRepository(session=session).get_by_file_id(file_id)
    if text is None or not text.layout or not 0 <= index < len(text.layout):
        raise ValueError(f"No text block {index} on this file")
    return text


async def _save_layout(
    session: "AsyncSession", *, text: ExtractedText, blocks: list[PageBlock], corrected_by: str
) -> None:
    """Write the text's blocks; flagged corrected so no OCR re-run overwrites the analyst's boxes."""
    await session.execute(
        update(ExtractedTextTable)
        .where(ExtractedTextTable.id == text.id)
        .values(
            layout=[block.model_dump(mode="json") for block in blocks] or None,
            is_content_corrected=True,
            content_corrected_by=corrected_by,
        )
    )


async def correct_block(
    session: "AsyncSession",
    *,
    file_id: str,
    index: int,
    box: BoundingBox | None = None,
    label: str | None = None,
    block_text: str | None = None,
    corrected_by: str,
) -> PageBlock:
    """Set where OCR block `index` of `file_id`'s text sits, its label, and/or its text (every copy). Caller commits.

    `block_text` replaces the text of a block that isn't in the file's text (no offsets); its lines become one
    line over the whole box.

    Raises `ValueError` when the file has no such block, the box isn't inside the page (0-1), or `block_text` is
    given for a block in the file's text (correct that through the text correction).
    """
    if box is not None:
        _check_box(box)
    text = await _text_with_block(session, file_id=file_id, index=index)
    layout = text.layout or []
    corrected = move_block(layout[index], box) if box is not None else layout[index]
    if label is not None:
        corrected = corrected.model_copy(update={"label": label, "is_corrected": True})
    if block_text is not None:
        if corrected.start_offset is not None:
            raise ValueError("This block is in the file's text: correct it through the text correction")
        corrected = corrected.model_copy(
            update={"text": block_text, "lines": [TextLine(text=block_text, box=corrected.box)], "is_corrected": True}
        )
    blocks = [corrected if number == index else block for number, block in enumerate(layout)]
    await _save_layout(session, text=text, blocks=blocks, corrected_by=corrected_by)
    return corrected


async def merge_blocks(session: "AsyncSession", *, file_id: str, indexes: list[int], corrected_by: str) -> PageBlock:
    """Merge OCR blocks of `file_id`'s text into one, where the first of them was (every copy). Caller commits.

    Only the layout changes: one box around them all, their lines in reading order (the text's order, else top to
    bottom), and the text they span. The file's text stays as it is.

    Raises `ValueError` when fewer than two blocks are given, one doesn't exist, or they are on different pages.
    """
    chosen_indexes = sorted(set(indexes))
    if len(chosen_indexes) < 2:
        raise ValueError("Pick at least two blocks to merge")
    text = await _text_with_block(session, file_id=file_id, index=chosen_indexes[-1])
    layout = text.layout or []
    if chosen_indexes[0] < 0:
        raise ValueError(f"No text block {chosen_indexes[0]} on this file")
    chosen = sorted(
        (layout[index] for index in chosen_indexes),
        key=lambda block: (
            block.start_offset if block.start_offset is not None else len(text.content or ""),
            block.box.ymin,
            block.box.xmin,
        ),
    )
    if len({block.page for block in chosen}) > 1:
        raise ValueError("Blocks on different pages can't be merged")
    lines = [line for block in chosen for line in (block.lines or [TextLine(text=block.text, box=block.box)])]
    starts = [block.start_offset for block in chosen if block.start_offset is not None]
    ends = [block.end_offset for block in chosen if block.end_offset is not None]
    merged = chosen[0].model_copy(
        update={
            "text": "\n".join(block.text for block in chosen),
            "box": BoundingBox(
                xmin=min(block.box.xmin for block in chosen),
                ymin=min(block.box.ymin for block in chosen),
                xmax=max(block.box.xmax for block in chosen),
                ymax=max(block.box.ymax for block in chosen),
            ),
            "lines": lines,
            "start_offset": min(starts) if starts else None,
            "end_offset": max(ends) if ends else None,
            "is_corrected": True,
        }
    )
    blocks = [
        merged if number == chosen_indexes[0] else block
        for number, block in enumerate(layout)
        if number == chosen_indexes[0] or number not in chosen_indexes
    ]
    await _save_layout(session, text=text, blocks=blocks, corrected_by=corrected_by)
    return merged


async def _first_block(
    session: "AsyncSession", *, file_id: str, block: PageBlock, corrected_by: str, dry_run: bool
) -> TextCorrectionSummary:
    """A file with no text gets an analyst's block as its text, on every copy of its bytes.

    Stored like OCR text of that page (so it can be corrected like OCR), marked corrected so an OCR run keeps it;
    the steps that read text are queued, as when OCR fills a text.
    """
    from cipher.orchestration.ocr import _write  # the OCR stage module loads heavy extras: imported on use

    file = await PostgresFileRepository(session=session).get_file_by_id(file_id=file_id)
    if file is None:
        raise ValueError(f"No file {file_id}")
    copies = [copy.id for copy in await PostgresFileRepository(session=session).find_duplicates(sha256=file.sha256)]
    copies = copies or [file_id]
    summary = TextCorrectionSummary(file_count=len(copies), kept_count=0)
    if dry_run:
        return summary
    content = block.text
    stored = ExtractedTextCreate(
        file_id=file_id,
        content=content,
        extractor=TextExtractor.PYOCR,
        metadata=DocumentMetadata(filename=file.filename, image_pages=[block.page], ocr_pages=[block.page]),
        is_content_corrected=True,
        content_corrected_by=corrected_by,
        corrected_ranges=[(0, len(content))],
        layout=[block.model_copy(update={"start_offset": 0, "end_offset": len(content)})],
    )
    await _write(session, stored, None)
    written = await PostgresExtractedTextRepository(session=session).get_by_file_id(file_id)
    if written is None:
        raise ValueError(f"The text of file {file_id} wasn't stored")
    for copy_id in copies:
        if copy_id != file_id:
            await _write(session, stored.model_copy(update={"file_id": copy_id}), None, text_id=written.id)
    await _label_has_text(session, file_ids=copies, has=True, labelled_by=corrected_by)
    await session.commit()
    summary.is_saved = True
    return summary


def _shift_layout(correction: TextCorrection, blocks: list[PageBlock]) -> list[PageBlock]:
    """Blocks the correction left alone, at their new offsets; text added between two blocks joins neither."""
    shifted = []
    for block in blocks:
        if block.start_offset is not None and block.end_offset is not None:
            start, _ = correction.map_position(block.start_offset, bias="right")
            end, _ = correction.map_position(block.end_offset, bias="left")
            block = block.model_copy(update={"start_offset": start, "end_offset": end})
        shifted.append(block)
    return shifted


def without_block(content: str, block: PageBlock) -> str:
    """`content` without `block`'s text, the marks leading its line and the break after it.

    The leading marks are a heading's `#` or a list bullet; the break is the one before the block when it is
    the text's last.
    """
    if block.start_offset is None or block.end_offset is None:
        return content
    start, end = block.start_offset, block.end_offset
    line_start = content.rfind("\n", 0, start) + 1
    if not has_text(content[line_start:start]):
        start = line_start
    if content[end:].strip():
        end = len(content) - len(content[end:].lstrip())
    else:
        start, end = len(content[:start].rstrip()), len(content)
    return content[:start] + content[end:]


def with_block(content: str, layout: list[PageBlock], *, block: PageBlock) -> tuple[str, list[PageBlock]]:
    """`content` and `layout` with `block` (no offsets yet) added where it reads on its page.

    It follows the last placed block above it (top to bottom, then left to right), or comes before the
    first placed block when none is above; with no placed block at all it ends the text.
    """

    def key(item: PageBlock) -> tuple[int, float, float]:
        return item.page, item.box.ymin, item.box.xmin

    placed = [(index, item) for index, item in enumerate(layout) if item.end_offset is not None]
    above = [(index, item) for index, item in placed if key(item) <= key(block)]
    if above:
        index, anchor = above[-1]
        at, prefix, suffix, position = anchor.end_offset or 0, "\n\n", "", index + 1
    elif placed:
        index, anchor = placed[0]
        at, prefix, suffix, position = anchor.start_offset or 0, "", "\n\n", index
    else:
        at, prefix, suffix = len(content), "\n\n" if content.strip() else "", ""
        position = next((index for index, item in enumerate(layout) if key(item) > key(block)), len(layout))
    new_content = content[:at] + prefix + block.text + suffix + content[at:]
    start = at + len(prefix)
    added = block.model_copy(update={"start_offset": start, "end_offset": start + len(block.text)})
    shifted = _shift_layout(TextCorrection(content, new_content), layout)
    return new_content, [*shifted[:position], added, *shifted[position:]]


async def remove_block(
    session: "AsyncSession",
    *,
    file_id: str,
    index: int,
    corrected_by: str,
    chunk_store: "ChunkRetrievalRepository",
    rerun: list[EnrichmentType] | None = None,
    embed: EmbedPassages | None = None,
    tokenizer=None,
    dry_run: bool = False,
) -> TextCorrectionSummary:
    """Remove OCR block `index` -- OCR read text where there is none -- and its text, on every copy.

    The text goes through `correct_text` (marked names in it are lost; the dry run lists them). Removing
    the last of the text leaves the file with none, labelled not `has_text` by the analyst. A block whose
    text OCR couldn't place in the file's text only loses its box.
    """
    text = await _text_with_block(session, file_id=file_id, index=index)
    layout = text.layout or []
    block, rest = layout[index], [item for number, item in enumerate(layout) if number != index]
    content = without_block(text.content, block)
    if content != text.content:
        content = content if has_text(content) else ""
        return await correct_text(
            session,
            file_id=file_id,
            content=content,
            corrected_by=corrected_by,
            chunk_store=chunk_store,
            rerun=rerun,
            embed=embed,
            tokenizer=tokenizer,
            dry_run=dry_run,
            layout=_shift_layout(TextCorrection(text.content, content), rest),
        )
    copies = await PostgresExtractedTextRepository(session=session).get_copies(text.id)
    summary = TextCorrectionSummary(file_count=len(copies), kept_count=0)
    if not dry_run:
        await _save_layout(session, text=text, blocks=rest, corrected_by=corrected_by)
        await session.commit()
        summary.is_saved = True
    return summary


async def add_block(
    session: "AsyncSession",
    *,
    file_id: str,
    page: int,
    box: BoundingBox,
    text: str,
    corrected_by: str,
    chunk_store: "ChunkRetrievalRepository",
    rerun: list[EnrichmentType] | None = None,
    embed: EmbedPassages | None = None,
    tokenizer=None,
    dry_run: bool = False,
) -> TextCorrectionSummary:
    """Add a block of text OCR missed, drawn and typed by an analyst, to every copy of `file_id`'s text.

    A file with no text yet (OCR found none, or hasn't run) gets the block as its first text: see `_first_block`.

    Raises `ValueError` for an empty text or a box outside the page.
    """
    _check_box(box)
    if not text.strip():
        raise ValueError("Type the text that is in the box")
    extracted = await PostgresExtractedTextRepository(session=session).get_by_file_id(file_id)
    block = PageBlock(page=page, text=text.strip(), box=box, is_corrected=True)
    if extracted is None:
        return await _first_block(session, file_id=file_id, block=block, corrected_by=corrected_by, dry_run=dry_run)
    content, layout = with_block(extracted.content, extracted.layout or [], block=block)
    return await correct_text(
        session,
        file_id=file_id,
        content=content,
        corrected_by=corrected_by,
        chunk_store=chunk_store,
        rerun=rerun,
        embed=embed,
        tokenizer=tokenizer,
        dry_run=dry_run,
        layout=layout,
    )
