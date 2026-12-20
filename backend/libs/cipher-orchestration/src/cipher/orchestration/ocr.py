"""OCR workflow: image-based PDF pages and images -> `ExtractedText`, via a pyocr engine.

Indra OCR in-process on CPU by default (keeps each text block's box: `ExtractedText.layout`), or
jina-ocr-v1 (pyvllm's `ocr` model, GPU, text only) with `--engine jina`.

Runs after `extract-text`. PDFs keep their xberg extraction for pages with a real
text layer; only pages pdfium finds (near) empty, or with right-to-left text stored backwards
(`pyocr.pages.unreadable_pages`), go to the model, and the result
is merged page-by-page into the same `ExtractedText` row (`metadata.ocr_pages`
records which pages are OCR'd). Images get a new row. Either way `prechunked`
carries one span per page so chunks keep real page numbers.

Speed: files are kept in a rolling in-flight window (not batch-and-wait), and the
service decodes every page of every in-flight file concurrently, so the GPU stays
saturated. Images are gated by zero-shot CLIP tags scored against the embeddings
`embed-images` already stored -- no image is re-read to decide. The gate's score is
kept as the file's `tag_scores["has_text"]`, so the cut-off can be reviewed and tuned.
"""

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from loguru import logger
from pyocr.capabilities import IMAGE_FILETYPES, PDF_FILETYPES, SUPPORTED_FILETYPES
from pyocr.pages import DEFAULT_MIN_CHARS, PDFIUM_LOCK, unreadable_pages
from pyocr.schemas import OcrRequest, OcrResponse
from sqlalchemy import select
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresExtractedTextRepository,
    PostgresFileRepository,
    PostgresImageRepository,
)
from cipher.datastores.postgres.tables.tag import TagTable
from cipher.orchestration.blank_images import blank_labels
from cipher.orchestration.image_size import DEFAULT_MIN_IMAGE_SIDE, is_below_min_side
from cipher.schemas._base.common import ModelTagType
from cipher.schemas.content.document import DocumentMetadata, DocumentStructureNode
from cipher.schemas.content.extraction import (
    ExtractedText,
    ExtractedTextCreate,
    ExtractionContentFormat,
    PrechunkedSpan,
    TextExtractor,
)
from cipher.schemas.content.layout import PageBlock
from cipher.schemas.ingestion.enrichment import EnrichableType, EnrichmentType
from cipher.schemas.interaction.tag import HAS_TEXT_TAG, TagSourceType, TagTargetType
from cipher.utils.uri import local_copy

if TYPE_CHECKING:
    from pyocr.indra import IndraOcr
    from pyocr.jina import JinaOcr
    from setfitcv.model import CLIP
    from sqlalchemy.ext.asyncio import AsyncSession

DEFAULT_CLIP_TAGS = (
    "a screenshot",
    "a scanned document",
    "a photo of a document",
    "a receipt",
    "a handwritten note",
    "a sign with text",
    "a presentation slide",
    "a chart or diagram",
    "a map",
)
DEFAULT_CLIP_NEGATIVE_TAGS = (
    "a photo of a person",
    "a photo of a group of people",
    "a landscape photo",
    "a photo of an animal",
    "a photo of food",
    "a photo of a building",
    "a photo of an object",
)
# Enrichments that read `ExtractedText.content` and append rows (not idempotent per file).
_TEXT_CONSUMERS = (
    EnrichmentType.SELECTOR_EXTRACTION,
    EnrichmentType.ENTITY_EXTRACTION,
    EnrichmentType.EVENT_EXTRACTION,
    EnrichmentType.RELATIONSHIP_EXTRACTION,
)

# Steps that overwrite rather than append, so they simply run again over the new text.
_RERUNNABLE_TEXT_CONSUMERS = (EnrichmentType.LANGUAGE_DETECTION, EnrichmentType.TRANSLATION)


@dataclass
class ClipTagFilter:
    """Zero-shot CLIP gate: keep an image when its probability mass on `tags` clears `threshold`."""

    tag_embeddings: np.ndarray
    positive_count: int
    threshold: float
    model_name: str

    @classmethod
    def from_model(
        cls, model: "CLIP", model_name: str, tags: list[str], negative_tags: list[str], threshold: float = 0.5
    ) -> "ClipTagFilter":
        """Embed the tag prompts once with the CLIP text tower; `model_name` is recorded on the scores."""
        input_ids = model.preprocess_txt([*tags, *negative_tags])["input_ids"]
        return cls(
            tag_embeddings=np.asarray(model.embed_txt_batch(input_ids), dtype=np.float32),
            positive_count=len(tags),
            threshold=threshold,
            model_name=model_name,
        )

    def score(self, embedding: list[float]) -> float:
        """Softmax over all tags (CLIP logit scale 100); the probability mass on the text-bearing ones."""
        vector = np.asarray(embedding, dtype=np.float32)
        logits = 100.0 * self.tag_embeddings @ (vector / np.linalg.norm(vector))
        probabilities = np.exp(logits - logits.max())
        probabilities /= probabilities.sum()
        return float(probabilities[: self.positive_count].sum())


async def analyst_has_text_labels(session: "AsyncSession", *, sha256s: list[str]) -> dict[str, ModelTagType]:
    """The latest analyst `has_text` label on each of this content, where one was given."""
    rows = await session.execute(
        select(TagTable.target_id, TagTable.label)
        .where(
            TagTable.target_type == TagTargetType.CONTENT,
            TagTable.tag == HAS_TEXT_TAG,
            TagTable.source_type == TagSourceType.USER,
            TagTable.label.is_not(None),
            TagTable.target_id.in_(sha256s),
        )
        .order_by(TagTable.date_updated)
    )
    return {sha256: label for sha256, label in rows.all()}


async def queue_ocr_enrichments(
    session: "AsyncSession",
    dataset_id: str,
    filetypes: list[str] | None = None,
    clip_filter: ClipTagFilter | None = None,
) -> int:
    """Queue OCR for eligible files; filetypes default to every PDF + supported image type.

    An analyst's `has_text` label decides before any model: labelled not `has_text`, a file is never
    queued; labelled `has_text`, an image skips the text gate. Images tagged `blank` are left out. PDFs wait for `extract-text` (their OCR
    merges into that row, and a later extract-text would otherwise overwrite it). With `clip_filter`,
    every candidate image's score is stored as its `has_text` tag score and only those at or above the
    threshold are queued -- the rest stay unqueued, so a later unfiltered run still reaches them.
    """
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    extracted_text_repo = PostgresExtractedTextRepository(session=session)
    wanted = sorted(SUPPORTED_FILETYPES & set(filetypes)) if filetypes else sorted(SUPPORTED_FILETYPES)
    candidates = await enrichment_repo.get_unqueued_files(
        dataset_id=dataset_id, enrichment_type=EnrichmentType.OCR, filetypes=wanted
    )
    labels = await analyst_has_text_labels(session, sha256s=[c["sha256"] for c in candidates])
    if declined := [c for c in candidates if labels.get(c["sha256"]) == ModelTagType.NEGATIVE]:
        logger.info(f"Skipping {len(declined)} files an analyst labelled as having no text")
        candidates = [c for c in candidates if c not in declined]

    pdf_ids = [c["id"] for c in candidates if c["filetype"] in PDF_FILETYPES]
    ready_pdf_ids = await extracted_text_repo.get_file_ids_with_text(pdf_ids)
    if waiting := len(pdf_ids) - len(ready_pdf_ids):
        logger.warning(f"{waiting} PDFs have no extracted text yet -- run `extract-text` first; skipping them")

    images = [c for c in candidates if c["filetype"] in IMAGE_FILETYPES]
    blank = await blank_labels(session, sha256s=[c["sha256"] for c in images])
    images = [
        c
        for c in images
        if blank.get(c["sha256"]) != ModelTagType.POSITIVE or labels.get(c["sha256"]) == ModelTagType.POSITIVE
    ]
    if clip_filter and images:
        embeddings = await PostgresImageRepository(session=session).get_embeddings(list({c["sha256"] for c in images}))
        if unembedded := sum(c["sha256"] not in embeddings for c in images):
            logger.warning(f"{unembedded} images have no CLIP embedding -- run `embed-images` first; skipping them")
        scores = {c["id"]: clip_filter.score(embeddings[c["sha256"]]) for c in images if c["sha256"] in embeddings}
        await PostgresFileRepository(session=session).set_tag_scores(
            tag=HAS_TEXT_TAG, scores=scores, model=clip_filter.model_name
        )
        kept = [
            c
            for c in images
            if labels.get(c["sha256"]) == ModelTagType.POSITIVE or scores.get(c["id"], 0.0) >= clip_filter.threshold
        ]
        logger.info(f"CLIP text gate kept {len(kept)} of {len(images)} images")
        images = kept

    count = await enrichment_repo.queue_enrichments_for_files(
        file_ids=[*ready_pdf_ids, *(c["id"] for c in images)], enrichment_type=EnrichmentType.OCR
    )
    await session.commit()
    logger.info(f"Queued {count} ocr enrichments")
    return count


def _page_spans(page_texts: list[tuple[int, str]]) -> tuple[str, list[PrechunkedSpan]]:
    """Join pages with blank lines, one prechunked span per non-empty page (char offsets)."""
    parts, spans, offset = [], [], 0
    for number, text in page_texts:
        text = text.strip()
        if not text:
            continue
        if parts:
            offset += 2
        spans.append(
            PrechunkedSpan(
                content=text, start_offset=offset, end_offset=offset + len(text), first_page=number, last_page=number
            )
        )
        parts.append(text)
        offset += len(text)
    return "\n\n".join(parts), spans


_WORD_GAP = r"[\s|:\-]+"


def _locate_blocks(blocks: list[PageBlock], text: str, offset: int) -> list[PageBlock]:
    """`blocks` with their offsets in the file's text: each found in its page's `text` (at `offset`) in order.

    What sits between two words may differ: the markdown joins a block's lines with spaces, and a table's cells
    with pipes. A block not in the text (a page header or footer the OCR left out) keeps no offsets.
    """
    located, cursor = [], 0
    for block in blocks:
        words = block.text.split()
        pattern = re.compile(_WORD_GAP.join(re.escape(word) for word in words)) if words else None
        match = pattern and (pattern.search(text, cursor) or pattern.search(text))
        if match:
            cursor = match.end()
            block = block.model_copy(
                update={"start_offset": offset + match.start(), "end_offset": offset + match.end()}
            )
        located.append(block)
    return located


def _native_page_texts(path: Path) -> dict[int, str]:
    """Per-page text from xberg itself, for the pages of a mixed PDF that weren't OCR'd."""
    from kreuzberg import PageConfig, extract_file_sync  # noqa: PLC0415
    from pyxberg.config import extraction_config  # noqa: PLC0415

    with PDFIUM_LOCK:  # the same pdfium pyocr renders with: unlocked, the two corrupted the heap
        result = extract_file_sync(
            str(path), config=extraction_config(disable_ocr=True, pages=PageConfig(extract_pages=True))
        )
    return {page["page_number"]: page["content"] or "" for page in result.pages or []}


def build_ocr_extracted_text(
    file_resource: dict,
    response: OcrResponse,
    existing: ExtractedText | None,
    native_pages: dict[int, str],
) -> ExtractedTextCreate | None:
    """Merge OCR'd pages over the existing extraction (or start one). None when there's no text at all."""
    ocr_pages = {page.page_number: page for page in response.pages}
    page_texts = [
        (number, ocr_pages[number].markdown if number in ocr_pages else native_pages.get(number, ""))
        for number in range(1, response.page_count + 1)
    ]
    content, spans = _page_spans(page_texts)
    if not content and existing is None:
        return None
    span_by_page = {span.first_page: span for span in spans}
    layout = [
        block
        for page in response.pages
        if page.page_number in span_by_page
        for block in _locate_blocks(
            page.blocks, span_by_page[page.page_number].content, span_by_page[page.page_number].start_offset
        )
    ]

    base = existing.metadata if existing and isinstance(existing.metadata, DocumentMetadata) else None
    base = base or DocumentMetadata(filename=file_resource["filename"])
    figures = [
        DocumentStructureNode(
            id=f"ocr-p{page.page_number}-figure-{index}",
            node_type="figure",
            text=region.text,
            page=page.page_number,
            bounding_box=region.bounding_box,
        )
        for page in response.pages
        for index, region in enumerate(page.regions)
    ]
    tables = [
        *(t for t in base.tables or [] if t.page_number not in ocr_pages),
        *(t for page in response.pages for t in page.tables),
    ]
    nodes = [*(n for n in base.document_structure or [] if n.page not in ocr_pages), *figures]
    metadata = base.model_copy(
        update={
            "page_count": response.page_count,
            "ocr_pages": sorted(ocr_pages),
            "ocr_model": response.model,
            "tables": tables or None,
            "document_structure": nodes or None,
        }
    )
    return ExtractedTextCreate(
        file_id=file_resource["id"],
        content=content,
        content_format=ExtractionContentFormat.MARKDOWN,
        extractor=TextExtractor.PYOCR,
        metadata=metadata,
        prechunked=spans or None,
        layout=layout or None,
    )


async def _ocr_file(
    client: "JinaOcr | IndraOcr", file_resource: dict, min_chars: int, force: bool, figures: bool, min_image_side: int
) -> tuple[OcrResponse, dict[int, str]] | None:
    """Network + CPU only (no DB): pick pages, call the service, fetch native text for mixed PDFs."""
    with local_copy(file_resource["uri"]) as path:
        if file_resource["filetype"] in IMAGE_FILETYPES and is_below_min_side(path, min_image_side):
            return None
        pages = None
        if file_resource["filetype"] in PDF_FILETYPES and not force:
            pages = await asyncio.to_thread(unreadable_pages, path, min_chars)
            if not pages:
                return None
        response = await client.ocr(path, OcrRequest(pages=pages, figures=figures))
        native = {}
        if file_resource["filetype"] in PDF_FILETYPES and len(response.pages) < response.page_count:
            native = await asyncio.to_thread(_native_page_texts, path)
    return response, native


def _has_text(extracted: ExtractedText | None) -> bool:
    return extracted is not None and any(ch.isalnum() for ch in extracted.content)


def _copy_for(
    source: ExtractedText | ExtractedTextCreate, file_resource: dict, existing: ExtractedText | None
) -> ExtractedTextCreate:
    """A content-identical file's OCR result, re-labelled with this file's own name/email context."""
    own = existing.metadata if existing and isinstance(existing.metadata, DocumentMetadata) else None
    return ExtractedTextCreate(
        file_id=file_resource["id"],
        content=source.content,
        content_format=source.content_format,
        extractor=source.extractor,
        prechunked=source.prechunked,
        is_content_corrected=source.is_content_corrected,
        content_corrected_by=source.content_corrected_by,
        corrected_ranges=source.corrected_ranges,
        layout=source.layout,
        metadata=source.metadata.model_copy(
            update={
                "filename": file_resource["filename"],
                "sent_from": own.sent_from if own else None,
                "sent_to": own.sent_to if own else [],
            }
        )
        if source.metadata
        else None,
    )


async def _write(
    session: "AsyncSession",
    extracted: ExtractedTextCreate,
    existing: ExtractedText | None,
    *,
    text_id: str | None = None,
) -> bool:
    """Persist OCR text (or, with `text_id`, point the file at that stored text) and requeue what reads it.

    True when older mentions may now be stale. A text an analyst corrected is left as it is. Otherwise
    text always gets re-embedded, and its language detection and translation re-run (each skips a text
    it has already processed). Mention-producing consumers are only re-run when the file had no text
    before -- they append rows, so re-running over replaced text would duplicate mentions; those files
    are reported instead.
    """
    if existing is not None and existing.is_content_corrected:
        return False
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    extracted_text_repo = PostgresExtractedTextRepository(session=session)
    if text_id is None:
        await extracted_text_repo.upsert(extracted)
    else:
        await extracted_text_repo.attach(copies=[(extracted.file_id, text_id, extracted.metadata)])
    file_ids = [extracted.file_id]
    await enrichment_repo.requeue(file_ids=file_ids, enrichment_type=EnrichmentType.TEXT_EMBEDDING, create_missing=True)
    for enrichment_type in _RERUNNABLE_TEXT_CONSUMERS:
        await enrichment_repo.requeue(file_ids=file_ids, enrichment_type=enrichment_type)
    if not _has_text(existing):
        for enrichment_type in _TEXT_CONSUMERS:
            await enrichment_repo.requeue(file_ids=file_ids, enrichment_type=enrichment_type)
        return False
    for enrichment_type in _TEXT_CONSUMERS:
        if await enrichment_repo.get_enrichment_ids_for(enrichable_ids=file_ids, enrichment_type=enrichment_type):
            return True
    return False


async def _ocr_source(
    *,
    file_repo: PostgresFileRepository,
    extracted_text_repo: PostgresExtractedTextRepository,
    resource: dict,
    ocr_model: str,
) -> ExtractedText | None:
    """Another copy of these bytes whose text `ocr_model` read -- an xberg-inline (EasyOCR) text doesn't count."""
    copies = [
        file.id for file in await file_repo.find_duplicates(sha256=resource["sha256"]) if file.id != resource["id"]
    ]
    for text in (await extracted_text_repo.get_by_file_ids(copies)).values():
        if text.extractor == TextExtractor.PYOCR and getattr(text.metadata, "ocr_model", None) == ocr_model:
            return text
    return None


async def dedupe_pending_ocr(session: "AsyncSession", dataset_id: str, ocr_model: str) -> tuple[int, int]:
    """Point files at the text `ocr_model` already read from another copy of their bytes (any dataset).

    A file that already holds that very text was requeued to be read again (e.g. for boxes), so it is read.

    Returns `(files deduped, files whose older mentions may now be stale)`.
    """
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    file_repo = PostgresFileRepository(session=session)
    extracted_text_repo = PostgresExtractedTextRepository(session=session)

    batch = await enrichment_repo.get_pending_batch(
        enrichment_type=EnrichmentType.OCR,
        enrichable_type=EnrichableType.FILE,
        batch_size=10_000,
        dataset_id=dataset_id,
    )
    resolved, stale = [], 0
    for item in batch:
        source = await _ocr_source(
            file_repo=file_repo, extracted_text_repo=extracted_text_repo, resource=item.resource, ocr_model=ocr_model
        )
        if source is None:
            continue
        existing = await extracted_text_repo.get_by_file_id(item.resource["id"])
        if existing is not None and existing.id == source.id:
            continue  # requeued to be read again: its copies only hold the text it already has
        stale += await _write(session, _copy_for(source, item.resource, existing), existing, text_id=source.id)
        resolved.append(item.enrichment.id)
    if resolved:
        await enrichment_repo.mark_completed_batch(resolved)
        logger.info(f"Pointed {len(resolved)} OCR copies at texts already read")
    await session.commit()
    return len(resolved), stale


async def ocr_workflow(
    session: "AsyncSession",
    client: "JinaOcr | IndraOcr",
    dataset_id: str,
    filetypes: list[str] | None = None,
    clip_filter: ClipTagFilter | None = None,
    concurrency: int = 32,
    min_chars: int = DEFAULT_MIN_CHARS,
    force: bool = False,
    figures: bool = False,
    min_image_side: int = DEFAULT_MIN_IMAGE_SIDE,
) -> int:
    """Queue, dedupe, then OCR a dataset's eligible files. Returns files whose text was written.

    Files sharing a sha256 within the run are sent to the model once: later twins wait
    for the first and share its text.
    """
    if not await client.health():
        raise RuntimeError(
            f"{client.model} is not available -- jina: `pyvllm up ocr` (analytics/pyvllm) or let `cipher ocr` start it; "
            "indra: `make download-indra` (analytics/pyocr) or set INDRA_OCR_MODEL_DIR"
        )
    await queue_ocr_enrichments(session=session, dataset_id=dataset_id, filetypes=filetypes, clip_filter=clip_filter)
    deduped, stale = await dedupe_pending_ocr(session=session, dataset_id=dataset_id, ocr_model=client.model)

    enrichment_repo = PostgresEnrichmentRepository(session=session)
    extracted_text_repo = PostgresExtractedTextRepository(session=session)
    total = await enrichment_repo.count_pending(
        enrichment_type=EnrichmentType.OCR, enrichable_type=EnrichableType.FILE, dataset_id=dataset_id
    )

    in_flight: dict[asyncio.Task, tuple] = {}
    twins: dict[str, list[tuple]] = {}
    exhausted = False
    written = skipped = failed = pages = truncated = 0

    def spawn(item, existing) -> None:
        task = asyncio.create_task(_ocr_file(client, item.resource, min_chars, force, figures, min_image_side))
        in_flight[task] = (item, existing)

    async def complete(item, extracted: ExtractedTextCreate | None, existing) -> None:
        nonlocal written, skipped, stale
        if extracted is None:
            skipped += 1
        else:
            stale += await _write(session, extracted, existing)
            written += 1
        await enrichment_repo.mark_completed_batch([item.enrichment.id])
        await session.commit()
        pbar.update(1)

    with tqdm(total=total, desc="OCR", unit=" file") as pbar:
        while True:
            # Top the window back up before waiting, so the service never idles between batches.
            while not exhausted and len(in_flight) < concurrency:
                batch = await enrichment_repo.get_pending_batch(
                    enrichment_type=EnrichmentType.OCR,
                    enrichable_type=EnrichableType.FILE,
                    batch_size=concurrency - len(in_flight),
                    dataset_id=dataset_id,
                )
                if not batch:
                    exhausted = True
                    break
                await enrichment_repo.mark_processing(enrichment_ids=[item.enrichment.id for item in batch])
                await session.commit()
                active = {entry[0].resource["sha256"] for entry in in_flight.values()}
                for item in batch:
                    existing = await extracted_text_repo.get_by_file_id(item.resource["id"])
                    if item.resource["sha256"] in active:
                        twins.setdefault(item.resource["sha256"], []).append((item, existing))
                    else:
                        active.add(item.resource["sha256"])
                        spawn(item, existing)
            if not in_flight:
                break

            done, _ = await asyncio.wait(in_flight, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                item, existing = in_flight.pop(task)
                waiting = twins.pop(item.resource["sha256"], [])
                try:
                    result = task.result()
                    extracted = None
                    if result is not None:
                        response, native = result
                        pages += len(response.pages)
                        truncated += sum(page.is_truncated for page in response.pages)
                        extracted = build_ocr_extracted_text(item.resource, response, existing, native)
                    await complete(item, extracted, existing)
                    for twin, twin_existing in waiting:
                        copied = _copy_for(extracted, twin.resource, twin_existing) if extracted else None
                        await complete(twin, copied, twin_existing)
                except Exception as e:
                    logger.error(f"OCR failed for file {item.resource['id']}: {e}")
                    await session.rollback()
                    await enrichment_repo.mark_failed({item.enrichment.id: e})
                    await session.commit()
                    failed += 1
                    pbar.update(1)
                    if waiting:
                        spawn(*waiting[0])
                        if waiting[1:]:
                            twins[item.resource["sha256"]] = waiting[1:]
                pbar.set_postfix(pages=pages, failed=failed)

    if stale:
        logger.warning(
            f"{stale} files already had text and extracted mentions before OCR; those mentions still reflect "
            "the old text -- `reset-entities` + re-run to re-extract them"
        )
    logger.success(
        f"OCR wrote text for {written} files ({pages} pages, {truncated} cut short after the model looped), "
        f"{deduped} deduped, {skipped} with nothing to OCR, {failed} failed"
    )
    return written + deduped


async def get_ocr_stats(session: "AsyncSession", dataset_id: str | None = None) -> dict:
    """OCR enrichment counts by status."""
    return await PostgresEnrichmentRepository(session=session).get_enrichment_stats(
        enrichable_type=EnrichableType.FILE, dataset_id=dataset_id, enrichment_type=EnrichmentType.OCR
    )
