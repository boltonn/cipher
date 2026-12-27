"""Email extraction workflow.

Emails always go through pyparse -- its structured EmailMetadata (real
from/to/cc/state/labels) is richer than xberg's flat email parsing, and
extracting an email is also the only way to recover its attachments as
their own files. This is therefore a dedicated pipeline rather than one
more branch of extract_documents.py: each pending email is parsed once,
its own text/metadata is persisted, and its attachments go into the output
store (through pyparse's child sink) and the `file` table with `parent_id`
set to the email and `path` where they were found (`<email path>/<name>`),
then are queued for their own extraction -- so a later extract_documents_workflow
run picks them up and can batch them through xberg alongside everything else.

`email`/MIME parsing is pure Python and holds the GIL, so threads were ~20% *slower* than a plain loop;
reading, parsing and the text cleanup (HTML to text, quoted blocks) run in worker processes instead, a
batch at a time, while this process does the database work (each batch's texts in one `upsert_many`, one
commit). Each worker writes the children it finds to the output store itself (content-addressed, so
concurrent writers are safe) and hands back their file rows.
"""

import asyncio
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
from multiprocessing import get_context
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

import anyio.to_thread
from loguru import logger
from sqlalchemy import update
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresExtractedTextRepository,
    PostgresFileRepository,
)
from cipher.datastores.postgres.tables.file import FileTable
from cipher.orchestration.extract_selectors import scan_workers
from cipher.orchestration.settings import output_store
from cipher.schemas.content.email import EmailMetadata
from cipher.schemas.content.extraction import ExtractedTextCreate, ExtractionContentFormat, TextExtractor
from cipher.schemas.ingestion.enrichment import EnrichableType, EnrichmentType
from cipher.schemas.ingestion.file import FileBase, FileCreate
from cipher.utils.output import OutputStore
from cipher.utils.uri import read_bytes

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# Fewer pending emails than this parse in this process: starting the workers costs ~4 s.
MIN_EMAILS_FOR_WORKERS = 1_000

# An attached email is extracted as an email of its own.
DEFAULT_ELIGIBLE_ATTACHMENT_GROUPS = frozenset({"document", "email"})


async def _persist_attachment(
    session: "AsyncSession",
    attachment: FileBase,
    dataset_id: str,
    parent_id: str,
    eligible_attachment_groups: frozenset[str],
    is_attachment: bool,
) -> None:
    """Insert an email's child file (an attachment, or an image the body shows) and queue it for extraction."""
    if attachment.path is None or attachment.uri is None:
        logger.warning(f"Attachment {attachment.filename!r} of file {parent_id} was not stored; no row made")
        return

    file_repo = PostgresFileRepository(session=session)
    file_create = FileCreate(
        **attachment.model_dump(exclude={"parent_id", "is_attachment"}),
        dataset_id=dataset_id,
        parent_id=parent_id,
        is_attachment=is_attachment,
    )
    # No commits here: each email is one savepoint in the batch (`extract_emails_workflow`), committed with it.
    file = await file_repo.upsert_file(file_create, commit=False)
    if file.is_attachment != is_attachment:  # a row from before attachments were marked
        await session.execute(update(FileTable).where(FileTable.id == file.id).values(is_attachment=is_attachment))

    if file.filetype_group in eligible_attachment_groups:
        enrichment_repo = PostgresEnrichmentRepository(session=session)
        await enrichment_repo.queue_enrichments_for_resource(
            enrichable_type=EnrichableType.FILE,
            enrichable_id=file.id,
            enrichment_types=[EnrichmentType.TEXT_EXTRACTION],
            commit=False,
        )


class _BlobSink:
    """One email's child files into the output store; each `path` is where it was found, `<email path>/<name>`."""

    def __init__(self, *, store: OutputStore, parent_path: str) -> None:
        self.store, self.prefix = store, parent_path.rstrip("/") + "/"
        self.seen: Counter[str] = Counter()
        self.stored: list[FileBase] = []

    def __call__(self, *, data: bytes, filename: str | None) -> FileBase:
        """Store the bytes, type them, and name the child uniquely within its email."""
        from pyparse.children import describe

        child = describe(data=data, filename=filename)
        with self.store.writer() as writer:
            writer.write(data)
            stored = writer.commit()
        child = child.model_copy(update={"uri": stored.uri, "path": self.prefix + self._unique(filename)})
        self.stored.append(child)
        return child

    def _unique(self, filename: str | None) -> str:
        """The name, or `attachment`, with `~2`, `~3` ... before the extension when it repeats."""
        name = (filename or "attachment").replace("/", "_").strip() or "attachment"
        self.seen[name] += 1
        if (n := self.seen[name]) == 1:
            return name
        stem, suffix = PurePosixPath(name).stem, PurePosixPath(name).suffix
        return f"{stem}~{n}{suffix}"


@dataclass(frozen=True, slots=True)
class _ParseJob:
    """One email file to read and parse in a worker; the store is reopened there from its uri."""

    uri: str
    filetype: str
    path: str
    store_uri: str
    scratch_dir: str
    save_inline_images: bool


@dataclass(slots=True)
class _Parsed:
    """What a worker made of one email: its text, metadata, encryption, and the child files it stored."""

    content: str
    metadata: EmailMetadata
    is_encrypted: bool
    children: list[FileBase] = field(default_factory=list)
    attachment_paths: set[str | None] = field(default_factory=set)


def _parse_email_file(job: _ParseJob) -> _Parsed:
    """Read and parse one email, store its children, and clean its text (no database; runs in a worker)."""
    from pyparse.parsers.email import EmailOptions, parse_email
    from pyparse.parsers.email.quotes import find_quoted_blocks
    from pyparse.parsers.text import html_to_text

    sink = _BlobSink(store=OutputStore(job.store_uri, scratch_dir=Path(job.scratch_dir)), parent_path=job.path)
    email = parse_email(
        read_bytes(job.uri),
        filetype=job.filetype,
        sink=sink,
        options=EmailOptions(save_inline_images=job.save_inline_images),
    )
    # The HTML body, stripped to plain text, is the preferred content: it's
    # usually the richer/authoritative part (multipart emails often carry a
    # degraded text/plain sibling), and persisting raw markup would waste the
    # embedding token budget and pollute search results with tags. The plain
    # part is only a fallback for emails with no HTML body at all.
    content = (html_to_text(email.html) if email.html else "") or email.plain or ""
    return _Parsed(
        content=content,
        metadata=email.metadata.model_copy(update={"quoted_blocks": find_quoted_blocks(content)}),
        is_encrypted=email.is_encrypted,
        children=sink.stored,
        attachment_paths={attachment.path for attachment in email.attachments},
    )


class _EmailParser:
    """Parses a batch of emails in worker processes, or in a thread when there are none (``workers=0``)."""

    def __init__(self, *, workers: int) -> None:
        self.pool = ProcessPoolExecutor(max_workers=workers, mp_context=get_context("spawn")) if workers else None

    def close(self) -> None:
        """Stop the workers."""
        if self.pool is not None:
            self.pool.shutdown(cancel_futures=True)

    async def parse(self, jobs: list[_ParseJob]) -> list[_Parsed | BaseException]:
        """Every job's result, or the exception it raised, in order."""
        if self.pool is None:
            return [await _parse_in_thread(job) for job in jobs]
        loop, pool = asyncio.get_running_loop(), self.pool
        return await asyncio.gather(
            *(loop.run_in_executor(pool, _parse_email_file, job) for job in jobs), return_exceptions=True
        )


async def _parse_in_thread(job: _ParseJob) -> _Parsed | BaseException:
    try:
        return await anyio.to_thread.run_sync(_parse_email_file, job)
    except Exception as e:  # noqa: BLE001 -- reported per email, like the pool's results
        return e


async def _store_email(
    session: "AsyncSession",
    *,
    file_resource: dict,
    parsed: _Parsed,
    eligible_attachment_groups: frozenset[str],
) -> ExtractedTextCreate:
    """Record what a worker parsed: the email's encryption and its child files (queued for their own extraction)."""
    if parsed.is_encrypted != bool(file_resource.get("is_encrypted")):  # the parser knows best (.msg message class)
        await session.execute(
            update(FileTable).where(FileTable.id == file_resource["id"]).values(is_encrypted=parsed.is_encrypted)
        )

    # every child the sink stored -- attachments, and (when saved) images the body shows
    for child in parsed.children:
        await _persist_attachment(
            session=session,
            attachment=child,
            dataset_id=file_resource["dataset_id"],
            parent_id=file_resource["id"],
            eligible_attachment_groups=eligible_attachment_groups,
            is_attachment=child.path in parsed.attachment_paths,
        )
    return ExtractedTextCreate(
        file_id=file_resource["id"],
        content=parsed.content,
        content_format=ExtractionContentFormat.PLAIN,
        extractor=TextExtractor.PYPARSE,
        metadata=parsed.metadata,
    )


async def queue_email_extraction_enrichments(session: "AsyncSession", dataset_id: str) -> int:
    """Queue TEXT_EXTRACTION enrichments for a dataset's email files."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    count = await enrichment_repo.queue_enrichments_by_filter(
        dataset_id=dataset_id,
        enrichment_type=EnrichmentType.TEXT_EXTRACTION,
        filetype_group="email",
    )
    await session.commit()
    return count


async def extract_emails_workflow(
    session: "AsyncSession",
    dataset_id: str,
    eligible_attachment_groups: frozenset[str] = DEFAULT_ELIGIBLE_ATTACHMENT_GROUPS,
    batch_size: int = 200,
    store: OutputStore | None = None,
    save_inline_images: bool = True,
    workers: int | None = None,
) -> int:
    """Extract text for a dataset's emails, storing their attachments as files found in them. Returns emails processed.

    Every copy is parsed, since its headers are its own (`file.metadata`); its body text is stored once
    however many copies hold it. With `save_inline_images`, images their bodies show are stored the same
    way (never as attachments).
    Attachment bytes go into `store` (default: the dataset's output store, `<OUTPUT_URI>/<dataset_id>/`).
    `workers` processes parse (default `scan_workers()`, none under `MIN_EMAILS_FOR_WORKERS` pending; 0 parses
    in a thread of this process). The next batch is parsed while this one is written.
    """
    output = store or output_store(dataset_id=dataset_id)
    await queue_email_extraction_enrichments(session=session, dataset_id=dataset_id)

    enrichment_repo = PostgresEnrichmentRepository(session=session)
    extracted_text_repo = PostgresExtractedTextRepository(session=session)

    total = await enrichment_repo.count_pending(
        enrichment_type=EnrichmentType.TEXT_EXTRACTION,
        enrichable_type=EnrichableType.FILE,
        dataset_id=dataset_id,
        filetype_group_filter="email",
    )
    count = failed_count = 0
    if workers is None:
        workers = scan_workers() if total >= MIN_EMAILS_FOR_WORKERS else 0
    parser = _EmailParser(workers=workers)

    async def claim_and_parse() -> tuple[list, asyncio.Task[list[_Parsed | BaseException]]] | None:
        """Claim the next batch and start parsing it in the background."""
        batch = await enrichment_repo.get_pending_batch(
            enrichment_type=EnrichmentType.TEXT_EXTRACTION,
            enrichable_type=EnrichableType.FILE,
            batch_size=batch_size,
            dataset_id=dataset_id,
            filetype_group_filter="email",
        )
        if not batch:
            return None
        await enrichment_repo.mark_processing(enrichment_ids=[item.enrichment.id for item in batch])
        await session.commit()
        jobs = [
            _ParseJob(
                uri=item.resource["uri"],
                filetype=item.resource["filetype"],
                path=item.resource["path"],
                store_uri=str(output.root),
                scratch_dir=str(output.scratch_dir),
                save_inline_images=save_inline_images,
            )
            for item in batch
        ]
        return batch, asyncio.create_task(parser.parse(jobs))

    following = None
    with tqdm(total=total, desc="Extracting emails", unit=" email") as pbar, closing(parser):
        try:
            following = await claim_and_parse()
            while following is not None:
                batch, parsing = following
                parsed = await parsing
                following = await claim_and_parse()

                completed: list[str] = []
                texts: list[ExtractedTextCreate] = []
                failed: dict[str, str | BaseException] = {}
                for item, result in zip(batch, parsed, strict=True):
                    try:
                        if isinstance(result, BaseException):
                            raise result
                        async with session.begin_nested():
                            texts.append(
                                await _store_email(
                                    session,
                                    file_resource=item.resource,
                                    parsed=result,
                                    eligible_attachment_groups=eligible_attachment_groups,
                                )
                            )
                        completed.append(item.enrichment.id)
                    except Exception as e:
                        logger.error(f"Email extraction failed for file {item.resource['id']}: {e}")
                        failed[item.enrichment.id] = e
                try:
                    await extracted_text_repo.upsert_many(texts)
                except Exception as e:
                    logger.error(f"Storing the texts of {len(texts)} emails failed: {e}")
                    await session.rollback()
                    failed |= dict.fromkeys(completed, e)
                    completed = []

                if completed:
                    await enrichment_repo.mark_completed_batch(completed)
                await enrichment_repo.mark_failed(failed)
                await session.commit()

                count += len(completed)
                failed_count += len(failed)
                pbar.set_postfix(failed=failed_count)
                pbar.update(len(completed) + len(failed))
        finally:
            if following is not None:
                following[1].cancel()

    logger.success(f"Extracted text for {count} emails ({failed_count} failed)")
    return count
