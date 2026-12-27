"""Images embedded in documents become files of their own (`cipher extract-images`, pyparse).

One `image_extraction` row per PDF, Office or OpenDocument file (also `.doc` / `.ppt` / `.xls`). Each distinct
image in it is stored in the output store and becomes a `file` row like an email's inline image:
`parent_id` the document, `is_attachment` false, `path` where it was found,
`<document path>/<location>/<name>` (location: the package part, `page-<n>` or the OLE stream). The image
steps (embedding, faces, plates, OCR) then read it like any other image.

A copy of a document already read in the same dataset is not read again: its images hang off the first
copy, as archive members do. A re-run adds only images not yet recorded (`dataset_id`, `path`).
"""

import asyncio
import math
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from multiprocessing import get_context
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

import anyio.to_thread
from loguru import logger
from sqlalchemy import select
from tqdm import tqdm

from cipher.datastores.postgres.repositories import PostgresEnrichmentRepository, PostgresFileRepository
from cipher.datastores.postgres.tables.enrichment import EnrichmentTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.utils import any_of
from cipher.schemas.ingestion.enrichment import EnrichableType, EnrichmentType, ProcessingStatus
from cipher.schemas.ingestion.file import FileCreate
from cipher.utils.output import OutputStore
from cipher.utils.uri import read_bytes

if TYPE_CHECKING:
    from pyparse.parsers.document.images import EmbeddedImage
    from sqlalchemy.ext.asyncio import AsyncSession

MISSING_TOOL = "missing: "


async def queue_image_extraction(session: "AsyncSession", dataset_id: str) -> int:
    """Queue `image_extraction` for a dataset's documents not yet queued. Returns how many were queued."""
    from pyparse.parsers.document.images import SUPPORTED_FILETYPES

    enrichments = PostgresEnrichmentRepository(session=session)
    unqueued = await enrichments.get_unqueued_files(
        dataset_id=dataset_id, enrichment_type=EnrichmentType.IMAGE_EXTRACTION, filetypes=sorted(SUPPORTED_FILETYPES)
    )
    count = await enrichments.queue_enrichments_for_files(
        file_ids=[row["id"] for row in unqueued], enrichment_type=EnrichmentType.IMAGE_EXTRACTION
    )
    await session.commit()
    return count


async def _read_copies(session: "AsyncSession", *, dataset_id: str, sha256s: list[str]) -> set[str]:
    """Which of this content a copy in the dataset already had its images read from."""
    rows = await session.scalars(
        select(FileTable.sha256)
        .join(EnrichmentTable, EnrichmentTable.enrichable_id == FileTable.id)
        .where(
            FileTable.dataset_id == dataset_id,
            any_of(FileTable.sha256, sha256s),
            EnrichmentTable.enrichable_type == EnrichableType.FILE,
            EnrichmentTable.enrichment_type == EnrichmentType.IMAGE_EXTRACTION,
            EnrichmentTable.status == ProcessingStatus.COMPLETED,
        )
    )
    return set(rows.all())


def _read_images(uri: str, *, filetype: str) -> list["EmbeddedImage"]:
    from pyparse.parsers.document.images import iter_embedded_images

    return list(iter_embedded_images(read_bytes(uri), filetype=filetype))


def _child_files(images: list["EmbeddedImage"], *, document: dict, store: OutputStore) -> list[FileCreate]:
    """Store each image and describe it as a file found in the document."""
    from pyparse.children import describe

    prefix = document["path"].rstrip("/")
    seen: Counter[str] = Counter()
    children = []
    for image in images:
        name = f"{image.location}/{image.filename}"
        seen[name] += 1
        if seen[name] > 1:
            stem, suffix = PurePosixPath(image.filename).stem, PurePosixPath(image.filename).suffix
            name = f"{image.location}/{stem}~{seen[name]}{suffix}"
        described = describe(data=image.data, filename=image.filename)
        with store.writer() as writer:
            writer.write(image.data)
            stored = writer.commit()
        children.append(
            FileCreate(
                **described.model_dump(exclude={"path", "uri", "parent_id", "is_attachment", "dataset_id"}),
                path=f"{prefix}/{name}",
                uri=stored.uri,
                dataset_id=document["dataset_id"],
                parent_id=document["id"],
                is_attachment=False,
            )
        )
    return children


async def extract_images(
    session: "AsyncSession",
    *,
    dataset_id: str,
    store: OutputStore,
    batch_size: int = 64,
    workers: int = min(8, os.cpu_count() or 1),
) -> Counter[str]:
    """Read the pending documents' embedded images into files. Returns counts (documents, images, copies, failed).

    Documents are read in `workers` processes (pdfium isn't thread-safe); storing and recording stay here.
    """
    from pyparse.parsers.document.images import MissingToolError

    enrichments = PostgresEnrichmentRepository(session=session)
    files = PostgresFileRepository(session=session)
    total = await enrichments.count_pending(
        enrichment_type=EnrichmentType.IMAGE_EXTRACTION, enrichable_type=EnrichableType.FILE, dataset_id=dataset_id
    )
    batch_size = min(batch_size, math.ceil(total / 4) or 1)  # a small run shows its pace apart from its start-up too
    counts: Counter[str] = Counter()
    read_this_run: set[str] = set()
    pool = ProcessPoolExecutor(max_workers=workers, mp_context=get_context("spawn"))
    with pool, tqdm(total=total, desc="Embedded images", unit=" document") as progress:
        while batch := await enrichments.get_pending_batch(
            enrichment_type=EnrichmentType.IMAGE_EXTRACTION,
            enrichable_type=EnrichableType.FILE,
            batch_size=batch_size,
            dataset_id=dataset_id,
        ):
            await enrichments.mark_processing([item.enrichment.id for item in batch])
            await session.commit()
            already_read = read_this_run | await _read_copies(
                session, dataset_id=dataset_id, sha256s=[item.resource["sha256"] for item in batch]
            )
            completed: list[str] = []
            failed: dict[str, str | BaseException] = {}
            to_read = []
            for item in batch:
                if item.resource["sha256"] in already_read:
                    completed.append(item.enrichment.id)
                    counts["copies"] += 1
                else:
                    already_read.add(item.resource["sha256"])
                    to_read.append(item)
            loop = asyncio.get_running_loop()
            results = await asyncio.gather(
                *(
                    loop.run_in_executor(
                        pool, partial(_read_images, item.resource["uri"], filetype=item.resource["filetype"])
                    )
                    for item in to_read
                ),
                return_exceptions=True,
            )
            for item, images in zip(to_read, results, strict=True):
                document = item.resource
                try:
                    if isinstance(images, BaseException):
                        raise images
                    children = await anyio.to_thread.run_sync(
                        partial(_child_files, images, document=document, store=store)
                    )
                    await files.bulk_upsert_files(children)
                    await session.commit()
                except MissingToolError as error:
                    failed[item.enrichment.id] = f"{MISSING_TOOL}{error}"
                    counts["missing_tool"] += 1
                    continue
                except Exception as error:
                    logger.warning(f"Embedded images of file {document['id']} not read: {error}")
                    failed[item.enrichment.id] = error
                    counts["failed"] += 1
                    continue
                read_this_run.add(document["sha256"])
                completed.append(item.enrichment.id)
                counts["documents"] += 1
                counts["images"] += len(children)
                counts["documents_with_images"] += bool(children)
            await enrichments.mark_completed_batch(completed)
            await enrichments.mark_failed(failed)
            await session.commit()
            progress.update(len(batch))
    logger.success(
        f"Embedded images: {counts['images']:,} from {counts['documents_with_images']:,} of {counts['documents']:,} "
        f"documents ({counts['copies']:,} copies skipped, {counts['failed']:,} failed)"
    )
    return counts


async def extract_images_workflow(session: "AsyncSession", *, dataset_id: str, store: OutputStore) -> Counter[str]:
    """Queue then read a dataset's documents' embedded images."""
    await queue_image_extraction(session=session, dataset_id=dataset_id)
    return await extract_images(session, dataset_id=dataset_id, store=store)
