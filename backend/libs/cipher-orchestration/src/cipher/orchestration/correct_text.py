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

from sqlalchemy import delete, select, update

from cipher.datastores.postgres.repositories import (
    PostgresEntityRepository,
    PostgresExtractedTextRepository,
    PostgresFileRepository,
)
from cipher.datastores.postgres.repositories.chunk_retrieval import PostgresChunkRetrievalRepository
from cipher.datastores.postgres.tables.extracted_text import ExtractedTextTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.utils import normalize_name
from cipher.orchestration.embed_text import _build_chunk, _spans_for
from cipher.orchestration.extract_documents import DEFAULT_CHUNK_SIZE
from cipher.orchestration.extract_entities import _context
from cipher.orchestration.restage import REBUILT_IN_PLACE, restage_text_readers, text_change_impact
from cipher.schemas._base.detection import BoundingBox
from cipher.schemas.content.extraction import ExtractedText, PrechunkedSpan
from cipher.schemas.content.layout import PageBlock
from cipher.schemas.content.text_correction import (
    CorrectedMention,
    SpanFate,
    TextCorrection,
    TextCorrectionSummary,
)
from cipher.schemas.graph.mention import MentionedType
from cipher.schemas.graph.ontology import SelectorType
from cipher.schemas.ingestion.enrichment import EnrichmentType

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from cipher.datastores.base.retrieval import ChunkRetrievalRepository
    from cipher.schemas.content.search import TextChunk

EmbedPassages = Callable[[list[str]], Awaitable[list[list[float]]]]


def normalized_value_for(*, surface_text: str, selector_type: SelectorType | None) -> str:
    """The name-group / selector key a mention's text joins -- the same folding the extractors apply."""
    if selector_type is not None:
        from pyselectors.normalize import normalize_selector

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
) -> TextCorrectionSummary:
    """Replace `file_id`'s text (shared by every copy) with `content`. See the module docstring.

    `chunk_store` must be bound to `session`; `embed`/`tokenizer` are only needed to re-run text
    embedding. Raises `ValueError` when `rerun` names a step that can't be redone on these files.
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
            "layout": _carry_layout(correction, edited.layout),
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
    else:
        summary.chunk_count = await _carry_chunks(session, text_id=edited.id, correction=correction)
    await _assign_chunks(session, text_id=edited.id)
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


async def _carry_chunks(session: "AsyncSession", *, text_id: str, correction: TextCorrection) -> int:
    """Move the text's search chunks onto the new text in place: same ids and embeddings, new offsets and text."""
    from sqlalchemy import text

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
    from sqlalchemy import text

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


async def correct_block_box(session: "AsyncSession", *, file_id: str, index: int, box: BoundingBox) -> PageBlock:
    """Set where OCR block `index` of `file_id`'s text sits (shared by every copy). Caller commits.

    Raises `ValueError` when the file has no such block or the box isn't inside the page (0-1).
    """
    if not (0 <= box.xmin < box.xmax <= 1 and 0 <= box.ymin < box.ymax <= 1):
        raise ValueError("The box must lie inside the page (0-1) with a positive width and height")
    text = await PostgresExtractedTextRepository(session=session).get_by_file_id(file_id)
    layout = text.layout if text else None
    if text is None or not layout or not 0 <= index < len(layout):
        raise ValueError(f"No text block {index} on this file")
    moved = move_block(layout[index], box)
    blocks = [moved if number == index else block for number, block in enumerate(layout)]
    await session.execute(
        update(ExtractedTextTable)
        .where(ExtractedTextTable.id == text.id)
        .values(layout=[block.model_dump(mode="json") for block in blocks])
    )
    return moved
