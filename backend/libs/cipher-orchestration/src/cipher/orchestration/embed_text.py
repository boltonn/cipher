"""Text embedding workflow (Stage 2) -- chunk + embed extracted text into the chunk store.

Reads persisted `ExtractedText` rows (written by extract_emails.py /
extract_documents.py) rather than re-parsing files. When prechunked spans
already exist (chunker=kreuzberg was used at extraction time), those are
embedded directly -- no second split. Otherwise CLIR's `PlainTextChunker`
splits the extracted text now, using the same `chunk_size` as
extract_documents.py's xberg chunker so chunk boundaries don't drift
depending on which chunker produced them.

Chunking (CPU) and embedding (GPU) run as a producer/consumer pipeline
(mirrors embed_images.py) rather than one file at a time end-to-end -- doing
both stages inline per file serializes CPU tokenization and GPU inference,
leaving the GPU idle while the next file tokenizes. The producer tokenizes
files in a thread pool and feeds the consumer fixed-size span batches
regardless of which file they came from, so a heavily-chunked file doesn't
stall the GPU queue and a one-chunk email doesn't underfill a batch.
"""

import asyncio
import re
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NotRequired, TypedDict

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresExtractedTextRepository,
    PostgresFileRepository,
)
from cipher.datastores.postgres.utils import engine_of
from cipher.orchestration.extract_documents import DEFAULT_CHUNK_SIZE
from cipher.orchestration.settings import settings
from cipher.schemas.content.document import DocumentMetadata, DocumentTextChunk
from cipher.schemas.content.email import EmailMetadata, EmailTextChunk, MessageState
from cipher.schemas.content.extraction import ExtractedText
from cipher.schemas.content.search import TextChunk
from cipher.schemas.ingestion.enrichment import (
    DEFAULT_FILETYPE_GROUPS,
    TEXT_NATIVE_GROUPS,
    EnrichableType,
    EnrichmentBatchItem,
    EnrichmentType,
    ProcessingStatus,
)

if TYPE_CHECKING:
    from clir.models.pytorch import TextEmbeddingPytorchModel
    from clir.utils.text_chunk import PlainTextChunker

    from cipher.datastores.postgres.repositories.chunk_retrieval import PostgresChunkRetrievalRepository

# Both document and email files land here once their respective extraction
# workflow (extract_emails.py / extract_documents.py) has completed.
# OCR'd images carry text too, but only `ocr` queues them (most images have none).
_DEFAULT_GROUPS = DEFAULT_FILETYPE_GROUPS[EnrichmentType.TEXT_EMBEDDING]

# Tokenizing (CPU) is what the producer offloads here -- HF's fast (Rust)
# tokenizers release the GIL during encode, so threads (not processes) give
# real parallelism without the IPC cost of shipping large text blobs around.
_EXECUTOR = ThreadPoolExecutor(max_workers=4)

# Drop and rebuild the chunk search indexes only when a load adds at least this share of the table's rows;
# smaller loads insert into the live indexes (a full rebuild over every dataset's chunks takes minutes).
REBUILD_INDEXES_SHARE = 0.2

# Spam contributes noise chunks to the search index without triage value --
# skipped by default, overridable per run (embed-text --skip-email-state).
DEFAULT_SKIP_EMAIL_STATES = frozenset({MessageState.SPAM})


def _skip_email_state(extracted: ExtractedText, skip_email_states: frozenset[MessageState]) -> bool:
    return isinstance(extracted.metadata, EmailMetadata) and bool(
        skip_email_states.intersection(extracted.metadata.message_states())
    )


def _truncate_to_pages(extracted: ExtractedText, max_pages: int | None) -> str:
    """Approximate a page cap for content with no per-span page info.

    CLIR-chunked documents only know their total `page_count`, not where page
    boundaries fall in the extracted text, so the cap is applied as a
    proportional character truncation rather than an exact page cut.
    """
    page_count = getattr(extracted.metadata, "page_count", None)
    if max_pages is None or not page_count or page_count <= max_pages:
        return extracted.content
    return extracted.content[: (len(extracted.content) * max_pages) // page_count]


class _Span(TypedDict):
    """A piece of a file's text to embed: its offsets, and page/heading info when xberg chunked it."""

    content: str
    start_offset: int
    end_offset: int
    first_page: NotRequired[int | None]
    last_page: NotRequired[int | None]
    heading_path: NotRequired[list[str] | None]


def _split_if_oversized(span: _Span, chunker: "PlainTextChunker") -> list[_Span]:
    """Re-split a span that exceeds the token budget.

    xberg's own chunker (prechunked) can size by characters rather than
    tokens, and its markdown chunker treats some blocks (e.g. large tables)
    as atomic -- either way can hand back a span well over the embedding
    model's budget, which then OOMs the GPU on encode. CLIR's own chunk()
    output never exceeds the budget by construction, so this is a no-op for
    the non-prechunked path.
    """
    token_count = len(chunker.tokenizer(span["content"], add_special_tokens=False)["input_ids"])
    if token_count <= chunker.token_budget:
        return [span]
    base_offset = span["start_offset"]
    return [
        {
            "content": sub.content,
            "start_offset": base_offset + sub.start_offset,
            "end_offset": base_offset + sub.end_offset,
            # The re-chunker only knows characters, not page boundaries -- every
            # sub-span inherits the parent prechunked span's page/heading info.
            "first_page": span.get("first_page"),
            "last_page": span.get("last_page"),
            "heading_path": span.get("heading_path"),
        }
        for sub in chunker.chunk(span["content"])
    ]


_WORD_CHAR_RE = re.compile(r"\w", re.UNICODE)


def _has_content(text: str) -> bool:
    """True if `text` has at least one real letter/digit, not just whitespace.

    `.strip()` isn't enough: marketing emails routinely pad their HTML with
    runs of U+034F (combining grapheme joiner) and soft hyphens as anti-
    clipping filler -- neither is whitespace by `str.isspace()`, so a span
    made entirely of them looks non-empty to `.strip()` while rendering as
    nothing visible.
    """
    return _WORD_CHAR_RE.search(text) is not None


def _spans_for(extracted: ExtractedText, chunker: "PlainTextChunker", max_pages: int | None = None) -> list[_Span]:
    """Chunk boundaries either from xberg's own chunker (prechunked) or CLIR's now.

    `max_pages` caps how much of a long document gets embedded: prechunked
    spans carry real page numbers and are dropped past the cap; CLIR-chunked
    content falls back to `_truncate_to_pages`'s proportional cut.

    A content-free span (a page break, a signature separator, invisible
    email filler, ...) has nothing for BM25/kNN to match against, but would
    still surface as a hit via its parent file's denormalized `title` field
    -- an empty-looking result with no content to highlight. Dropped here
    rather than filtered at query time, since it's not worth embedding either.
    """
    if not extracted.prechunked:
        spans: list[_Span] = [
            {"content": s.content, "start_offset": s.start_offset, "end_offset": s.end_offset}
            for s in chunker.chunk(_truncate_to_pages(extracted, max_pages))
        ]
        return [s for s in spans if _has_content(s["content"])]
    spans: list[_Span] = [
        {
            "content": s.content,
            "start_offset": s.start_offset,
            "end_offset": s.end_offset,
            "first_page": s.first_page,
            "last_page": s.last_page,
            "heading_path": s.heading_path,
        }
        for s in extracted.prechunked
        if (max_pages is None or s.first_page is None or s.first_page <= max_pages) and _has_content(s.content)
    ]
    return [sub for span in spans for sub in _split_if_oversized(span, chunker) if _has_content(sub["content"])]


def _build_chunk(
    extracted: ExtractedText,
    dataset_id: str,
    filetype: str,
    sha256: str,
    span: _Span,
    chunk_index: int,
    embedding: list[float],
) -> TextChunk:
    base: dict[str, Any] = dict(
        dataset_id=dataset_id,
        file_id=extracted.file_id,
        sha256=sha256,
        duplicate_file_ids=[extracted.file_id],
        filetype=filetype,
        chunk_index=chunk_index,
        start_offset=span["start_offset"],
        end_offset=span["end_offset"],
        text=span["content"],
        embedding=embedding,
    )
    if isinstance(extracted.metadata, DocumentMetadata):
        # tables/document_structure are the whole document's structure, already
        # persisted once on ExtractedText -- denormalizing them onto every chunk
        # would repeat that payload per chunk for no query benefit.
        metadata = extracted.metadata.model_dump(exclude={"tables", "document_structure", "ocr_pages", "ocr_model"})
        # page_number/heading_path live on DocumentTextChunk itself, not on
        # DocumentMetadata -- only populated for prechunked (Kreuzberg) spans;
        # CLIR-chunked spans have no per-span page info by construction.
        return DocumentTextChunk(
            **base,
            **metadata,
            page_number=span.get("first_page"),
            heading_path=span.get("heading_path"),
        )
    if isinstance(extracted.metadata, EmailMetadata):
        return EmailTextChunk(**base, **extracted.metadata.model_dump())
    raise ValueError(f"No document/email metadata to embed for file_id={extracted.file_id!r}")


def _chunk_store(session: "AsyncSession", *, ranker: str):
    """The chunk store the embed pipeline writes to, bound to `session`: always Postgres.

    Chunks (text, spans and embeddings) are written to Postgres whichever backend serves search;
    `cipher sync-search` projects them into Elasticsearch (`cipher-chunks`) when `chunk_retrieval` is
    there. Rebuilt per session: the producer and consumer each use their own `AsyncSession`.
    """
    from cipher.datastores.postgres.repositories.chunk_retrieval import PostgresChunkRetrievalRepository

    return PostgresChunkRetrievalRepository(session=session, text_ranker=ranker)


async def _find_embedded_duplicate(
    file_repo: PostgresFileRepository,
    es_repo: "PostgresChunkRetrievalRepository",
    extracted_text_repo: PostgresExtractedTextRepository,
    extracted: ExtractedText,
    sha256: str,
) -> tuple[str, list[TextChunk]] | None:
    """Another file with this content hash, the same extracted text, and chunks: (its dataset, its chunks).

    Same bytes are not enough: OCR or an analyst's correction can change one copy's text, and a file being
    re-embedded must not find its own old chunks.
    """
    for duplicate_file in await file_repo.find_duplicates(sha256=sha256):
        if duplicate_file.id == extracted.file_id:
            continue
        other = await extracted_text_repo.get_by_file_id(duplicate_file.id)
        if other is None or other.content != extracted.content:
            continue
        chunks = await es_repo.list_by_file_id(duplicate_file.id)
        if chunks:
            return duplicate_file.dataset_id, chunks
    return None


async def dedupe_pending_text_embeddings(
    session: "AsyncSession",
    es_repo: "PostgresChunkRetrievalRepository",
    dataset_id: str | None = None,
    batch_size: int = 100,
    skip_email_states: frozenset[MessageState] = DEFAULT_SKIP_EMAIL_STATES,
    filetype_groups: Sequence[str] = _DEFAULT_GROUPS,
) -> int:
    """Resolve pending text embeddings whose content has already been embedded elsewhere.

    Two tiers, cheapest first:
    1. Same-dataset sibling: another file in this dataset with the same sha256
       already has indexed chunks -- attach this file to them (`duplicate_file_ids`)
       instead of storing/embedding a second copy. A dataset's file listing can
       legitimately contain the same content at multiple paths, so this is a real
       storage dedup, not just a compute shortcut.
    2. Cross-dataset: mirrors embed_images.py's image dedupe -- clone another
       dataset's already-embedded chunks (offsets/text/embeddings) onto this file's
       own chunks instead of re-running the GPU model. Storage isn't shared across
       datasets (a chunk's denormalized dataset_id/file_id/tags would otherwise leak
       one dataset's file identity into another's search results), only compute is.
    """
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    file_repo = PostgresFileRepository(session=session)
    extracted_text_repo = PostgresExtractedTextRepository(session=session)

    total = 0
    for group in filetype_groups:
        while True:
            batch = await enrichment_repo.get_pending_batch(
                enrichment_type=EnrichmentType.TEXT_EMBEDDING,
                enrichable_type=EnrichableType.FILE,
                batch_size=batch_size,
                dataset_id=dataset_id,
                filetype_group_filter=group,
            )
            if not batch:
                break

            resolved = []
            for item in batch:
                file_id, sha256 = item.resource["id"], item.resource["sha256"]
                extracted = await extracted_text_repo.get_by_file_id(file_id)
                if extracted is None:
                    continue
                duplicate = await _find_embedded_duplicate(
                    file_repo=file_repo,
                    es_repo=es_repo,
                    extracted_text_repo=extracted_text_repo,
                    extracted=extracted,
                    sha256=sha256,
                )
                if duplicate is None:
                    continue
                duplicate_dataset_id, duplicate_chunks = duplicate

                if duplicate_dataset_id == item.resource["dataset_id"]:
                    await es_repo.delete_by_file_id(file_id)
                    await es_repo.attach_duplicate(dataset_id=duplicate_dataset_id, sha256=sha256, file_id=file_id)
                    resolved.append(item.enrichment.id)
                    continue

                if _skip_email_state(extracted, skip_email_states):
                    # Skipped states are left pending for the producer, which
                    # marks them completed without indexing any chunks.
                    continue

                new_chunks = [
                    _build_chunk(
                        extracted=extracted,
                        dataset_id=item.resource["dataset_id"],
                        filetype=item.resource["filetype"],
                        sha256=sha256,
                        span={
                            "content": chunk.text,
                            "start_offset": chunk.start_offset,
                            "end_offset": chunk.end_offset,
                        },
                        chunk_index=chunk.chunk_index,
                        embedding=chunk.embedding,
                    )
                    for chunk in sorted(duplicate_chunks, key=lambda c: c.chunk_index)
                ]
                await es_repo.delete_by_file_id(file_id)
                await es_repo.bulk_index(new_chunks, show_progress=False)
                resolved.append(item.enrichment.id)

            if resolved:
                await enrichment_repo.mark_completed_batch(resolved)
                total += len(resolved)
                logger.info(f"Deduped {len(resolved)} text embeddings from existing content ({group})")

            # Always commit, even with nothing resolved -- get_pending_batch's
            # FOR UPDATE SKIP LOCKED holds a lock on the whole batch until
            # commit/rollback (see embed_images.py's dedupe_pending_embeddings).
            await session.commit()

            if len(resolved) < len(batch):
                # Remaining pending items are genuinely new content; stop here
                # rather than re-fetching the same unresolved rows forever.
                break

    return total


async def queue_text_embedding_enrichments(
    session: "AsyncSession", dataset_id: str, filetype_groups: Sequence[str] = _DEFAULT_GROUPS
) -> int:
    """Queue TEXT_EMBEDDING enrichments for a dataset's files in `filetype_groups`."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    total = 0
    for group in filetype_groups:
        queue = (
            enrichment_repo.queue_enrichments_by_filter
            if group in TEXT_NATIVE_GROUPS
            else enrichment_repo.queue_files_with_text
        )
        total += await queue(dataset_id=dataset_id, enrichment_type=EnrichmentType.TEXT_EMBEDDING, filetype_group=group)
    await session.commit()
    return total


@dataclass
class _PendingFile:
    """Tracks one file's spans as they trickle back embedded, possibly out of batch order."""

    item: EnrichmentBatchItem
    extracted: ExtractedText
    total: int
    seen: int = 0
    error: Exception | None = None
    chunks: list[TextChunk] = field(default_factory=list)


async def _producer(
    queue: "asyncio.Queue",
    session: "AsyncSession",
    chunker: "PlainTextChunker",
    dataset_id: str,
    group: str,
    batch_size: int,
    embed_batch_size: int,
    max_pages: int | None,
    skip_email_states: frozenset[MessageState],
    stats: dict,
    pbar: tqdm,
) -> None:
    """Producer: pull pending files, tokenize/chunk them (CPU), and feed batches.

    Feeds the consumer fixed-size span batches regardless of which file each
    span came from, so the GPU always gets a full batch even when file chunk
    counts vary wildly (a one-chunk email next to a thousand-chunk document).
    """
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    extracted_text_repo = PostgresExtractedTextRepository(session=session)
    loop = asyncio.get_event_loop()

    pending_spans: list[tuple[_PendingFile, _Span, int]] = []

    while True:
        batch = await enrichment_repo.get_pending_batch(
            enrichment_type=EnrichmentType.TEXT_EMBEDDING,
            enrichable_type=EnrichableType.FILE,
            batch_size=batch_size,
            dataset_id=dataset_id,
            filetype_group_filter=group,
        )
        if not batch:
            break

        await enrichment_repo.mark_processing(enrichment_ids=[item.enrichment.id for item in batch])
        await session.commit()

        for item in batch:
            extracted = await extracted_text_repo.get_by_file_id(item.resource["id"])
            if extracted is None:
                logger.error(f"No extracted text yet for file {item.resource['id']}")
                await enrichment_repo.mark_failed(
                    {item.enrichment.id: "No extracted text yet -- run extract-text first"}
                )
                await session.commit()
                stats["failed"] += 1
                pbar.update(1)
                continue

            if _skip_email_state(extracted, skip_email_states):
                await enrichment_repo.mark_completed_batch([item.enrichment.id])
                await session.commit()
                stats["skipped"] += 1
                pbar.update(1)
                continue

            try:
                spans = await loop.run_in_executor(_EXECUTOR, _spans_for, extracted, chunker, max_pages)
            except Exception as e:
                logger.error(f"Chunking failed for file {item.resource['id']}: {e}")
                await enrichment_repo.mark_failed({item.enrichment.id: e})
                await session.commit()
                stats["failed"] += 1
                pbar.update(1)
                continue

            if not spans:
                await enrichment_repo.mark_completed_batch([item.enrichment.id])
                await session.commit()
                stats["files"] += 1
                pbar.update(1)
                continue

            file_ctx = _PendingFile(item=item, extracted=extracted, total=len(spans))
            for i, span in enumerate(spans):
                pending_spans.append((file_ctx, span, i))
                if len(pending_spans) >= embed_batch_size:
                    await queue.put(pending_spans)
                    pending_spans = []

    if pending_spans:
        await queue.put(pending_spans)
    await queue.put(None)


async def _embedder(queue: "asyncio.Queue", embedded: "asyncio.Queue", *, model: "TextEmbeddingPytorchModel") -> None:
    """Embedder: run the model on span batches, so it keeps working while the consumer writes the last ones."""
    while (work := await queue.get()) is not None:
        contents = [span["content"] for _, span, _ in work]
        embeddings = await asyncio.to_thread(model.encode, contents, task="retrieval", is_query=False)
        await embedded.put((work, embeddings))
    await embedded.put(None)


async def _consumer(
    embedded: "asyncio.Queue",
    session: "AsyncSession",
    es_repo: "PostgresChunkRetrievalRepository",
    commit_batch_size: int,
    stats: dict,
    pbar: tqdm,
) -> None:
    """Consumer: turn embedded span batches into chunks and persist completed files."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    ready: list[_PendingFile] = []
    failed: list[_PendingFile] = []

    async def _flush() -> None:
        if not ready and not failed:
            return
        chunks = [c for f in ready for c in f.chunks]
        for f in ready:
            await es_repo.delete_by_file_id(f.item.resource["id"])
        if chunks:
            _, failed_chunks = await es_repo.bulk_index(chunks, show_progress=False)
            if failed_chunks:
                # Files are still marked completed below (per-chunk retry
                # isn't worth the machinery here), but the gap must not be
                # silent -- reset-text + re-run is the recovery path.
                logger.error(f"{failed_chunks} of {len(chunks)} chunks failed to index this flush")
        if ready:
            await enrichment_repo.mark_completed_batch([f.item.enrichment.id for f in ready])
        await enrichment_repo.mark_failed({f.item.enrichment.id: f.error for f in failed if f.error is not None})
        await session.commit()

        stats["files"] += len(ready)
        stats["failed"] += len(failed)
        stats["chunks"] += len(chunks)
        pbar.set_postfix(chunks=stats["chunks"], failed=stats["failed"])
        pbar.update(len(ready) + len(failed))
        ready.clear()
        failed.clear()

    while (item := await embedded.get()) is not None:
        work, embeddings = item
        for (file_ctx, span, idx), emb in zip(work, embeddings, strict=True):
            # A failed file's remaining spans still count toward `seen` --
            # skipping them would leave `seen < total` forever, so the file
            # would never flush and its enrichment would stay PROCESSING.
            if file_ctx.error is None:
                try:
                    chunk = _build_chunk(
                        extracted=file_ctx.extracted,
                        dataset_id=file_ctx.item.resource["dataset_id"],
                        filetype=file_ctx.item.resource["filetype"],
                        sha256=file_ctx.item.resource["sha256"],
                        span=span,
                        chunk_index=idx,
                        embedding=emb.tolist(),
                    )
                    file_ctx.chunks.append(chunk)
                except Exception as e:
                    logger.error(f"Embedding failed for file {file_ctx.item.resource['id']}: {e}")
                    file_ctx.error = e

            file_ctx.seen += 1
            if file_ctx.seen == file_ctx.total:
                (failed if file_ctx.error else ready).append(file_ctx)

        if len(ready) + len(failed) >= commit_batch_size:
            await _flush()

    await _flush()


async def embed_summary_chunks(
    session: "AsyncSession", chunk_store, *, dataset_id: str, model: "TextEmbeddingPytorchModel", batch_size: int = 64
) -> int:
    """Embed summary chunks written without one (`cipher summarize` doesn't load the embedding model)."""
    done = 0
    while pending := await chunk_store.summaries_missing_embedding(dataset_id, limit=batch_size):
        texts = [text for _, text in pending]
        embeddings = await asyncio.to_thread(model.encode, texts, task="retrieval", is_query=False)
        for (chunk_id, _), embedding in zip(pending, embeddings, strict=True):
            await chunk_store.set_embedding(chunk_id, [float(x) for x in embedding])
        await session.commit()
        done += len(pending)
    return done


async def _is_large_load(
    chunk_store: "PostgresChunkRetrievalRepository",
    enrichment_repo: PostgresEnrichmentRepository,
    *,
    pending_files: int,
) -> bool:
    """True when the pending files should add at least `REBUILD_INDEXES_SHARE` of the chunk table's rows.

    A large load is faster with the HNSW / tsvector / BM25 indexes dropped and rebuilt once at the end (and an
    interrupted bulk write can't corrupt them); a small one is faster inserting into the live indexes.
    New rows are estimated from the chunks per already-embedded file.
    """
    rows = await chunk_store.estimated_row_count()
    stats = await enrichment_repo.get_enrichment_stats(enrichment_type=EnrichmentType.TEXT_EMBEDDING)
    embedded_files = stats.get(EnrichmentType.TEXT_EMBEDDING, {}).get(ProcessingStatus.COMPLETED, 0)
    chunks_per_file = rows / embedded_files if embedded_files else 1.0
    expected = pending_files * max(chunks_per_file, 1.0)
    large = expected >= REBUILD_INDEXES_SHARE * rows
    logger.info(
        f"~{expected:,.0f} new chunks into ~{rows:,} rows: "
        + ("dropping search indexes, rebuilt after the load" if large else "keeping search indexes in place")
    )
    return large


async def embed_text_workflow(
    session: "AsyncSession",
    dataset_id: str,
    model: "TextEmbeddingPytorchModel",
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = 0,
    min_chunk_tokens: int = 0,
    batch_size: int = 20,
    embed_batch_size: int = 32,
    commit_batch_size: int = 20,
    max_pages: int | None = None,
    skip_email_states: frozenset[MessageState] = DEFAULT_SKIP_EMAIL_STATES,
    filetype_groups: Sequence[str] = _DEFAULT_GROUPS,
) -> int:
    """Chunk (if needed) and embed a dataset's extracted text into the chunk store (`chunk_retrieval` in `DATASTORE__*`).

    Runs documents and emails as separate producer -> embedder -> consumer
    pipelines (each with its own progress bar) so chunking, the model and the
    database writes overlap within a group instead of taking turns.

    `max_pages` caps how much of a long document gets embedded (see
    `_spans_for`); `skip_email_states` drops whole emails (spam by default)
    from the index. Both exist to keep chunk counts sane on large corpora.

    Returns the number of files embedded (not the number of chunks).
    """
    from clir.utils.text_chunk import PlainTextChunker

    _cfg = settings.retrieval
    _ranker = _cfg.text_ranker.value
    chunk_store = _chunk_store(session, ranker=_ranker)
    enrichment_repo = PostgresEnrichmentRepository(session=session)

    # A file only has ExtractedText once extract_emails_workflow /
    # extract_documents_workflow has processed it -- if extraction is still
    # pending/failed for this dataset, embedding now will just skip those
    # files (get_by_file_id returns None, marked failed) rather than embed
    # incomplete content, but it's cheaper to flag it up front.
    pending_extraction = await enrichment_repo.get_pending_batch(
        enrichment_type=EnrichmentType.TEXT_EXTRACTION,
        enrichable_type=EnrichableType.FILE,
        batch_size=1,
        dataset_id=dataset_id,
    )
    if pending_extraction:
        logger.warning(
            "This dataset has files not yet text-extracted -- embedding now will skip them. "
            "Consider running extract-text first (or again after)."
        )

    await queue_text_embedding_enrichments(session=session, dataset_id=dataset_id, filetype_groups=filetype_groups)
    await dedupe_pending_text_embeddings(
        session=session,
        es_repo=chunk_store,
        dataset_id=dataset_id,
        skip_email_states=skip_email_states,
        filetype_groups=filetype_groups,
    )

    pending_total = 0
    for g in filetype_groups:
        pending_total += await enrichment_repo.count_pending(
            enrichment_type=EnrichmentType.TEXT_EMBEDDING,
            enrichable_type=EnrichableType.FILE,
            dataset_id=dataset_id,
            filetype_group_filter=g,
        )
    if pending_total and await _is_large_load(chunk_store, enrichment_repo, pending_files=pending_total):
        await chunk_store.drop_search_indexes()

    # The chunker needs its own tokenizer instance: a fast (Rust) tokenizer is
    # a single mutably-borrowed object, and the consumer's model.encode()
    # re-borrows model.tokenizer (to set truncation/padding) concurrently with
    # the producer's chunking thread -- sharing one raises "Already borrowed".
    chunker = PlainTextChunker(
        tokenizer=deepcopy(model.tokenizer),
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        min_chunk_tokens=min_chunk_tokens,
    )

    engine = engine_of(session)
    total_count = total_failed = total_chunks = 0

    for group in filetype_groups:
        pending = await enrichment_repo.count_pending(
            enrichment_type=EnrichmentType.TEXT_EMBEDDING,
            enrichable_type=EnrichableType.FILE,
            dataset_id=dataset_id,
            filetype_group_filter=group,
        )
        if not pending:
            continue

        stats = {"files": 0, "failed": 0, "chunks": 0, "skipped": 0}
        queue: asyncio.Queue = asyncio.Queue(maxsize=4)
        embedded: asyncio.Queue = asyncio.Queue(maxsize=2)

        # _producer and _consumer run concurrently via gather, so each needs
        # its own AsyncSession -- a single session isn't safe for concurrent
        # use and will corrupt its transaction state under interleaved
        # commits/queries (see embed_images.py).
        with tqdm(total=pending, desc=f"Embedding {group}s", unit=" file") as pbar:
            async with (
                AsyncSession(engine, expire_on_commit=False) as producer_session,
                AsyncSession(engine, expire_on_commit=False) as consumer_session,
            ):
                await asyncio.gather(
                    _producer(
                        queue=queue,
                        session=producer_session,
                        chunker=chunker,
                        dataset_id=dataset_id,
                        group=group,
                        batch_size=batch_size,
                        embed_batch_size=embed_batch_size,
                        max_pages=max_pages,
                        skip_email_states=skip_email_states,
                        stats=stats,
                        pbar=pbar,
                    ),
                    _embedder(queue, embedded, model=model),
                    _consumer(
                        embedded=embedded,
                        session=consumer_session,
                        # rebind to the consumer's own session (see _chunk_store)
                        es_repo=_chunk_store(consumer_session, ranker=_ranker),
                        commit_batch_size=commit_batch_size,
                        stats=stats,
                        pbar=pbar,
                    ),
                )

        logger.success(
            f"Embedded {stats['files']} {group}s into {stats['chunks']} chunks "
            f"({stats['failed']} failed, {stats['skipped']} skipped by state)"
        )
        total_count += stats["files"]
        total_failed += stats["failed"]
        total_chunks += stats["chunks"]

    logger.success(f"Embedded text for {total_count} files into {total_chunks} chunks ({total_failed} failed)")
    if pending_total:
        await chunk_store.ensure_schema()  # rebuild whatever search index is missing (dropped above, or interrupted)
    summaries = await embed_summary_chunks(session, chunk_store, dataset_id=dataset_id, model=model)
    if summaries:
        logger.success(f"Embedded {summaries} summary chunks")
    # mentions extracted before these chunks existed (or whose chunk a re-embed replaced)
    from cipher.datastores.postgres.repositories.mention import PostgresMentionRepository

    anchored = await PostgresMentionRepository(session=session).backfill_chunk_ids(dataset_id=dataset_id)
    if anchored:
        logger.success(f"Anchored {anchored} mentions to their chunks")
    return total_count


async def get_text_embedding_stats(session: "AsyncSession", dataset_id: str | None = None) -> dict:
    """Get enrichment stats for text embedding."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    return await enrichment_repo.get_enrichment_stats(
        enrichable_type=EnrichableType.FILE,
        dataset_id=dataset_id,
        enrichment_type=EnrichmentType.TEXT_EMBEDDING,
    )
