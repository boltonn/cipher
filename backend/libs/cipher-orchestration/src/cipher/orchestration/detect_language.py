"""Language detection (`language_detection`): the language of every chunk, as `chunk.language`.

Per chunk, not per file: one email can be an English subject, a Russian body and an English
footer. Feeds the search language filter, a file's language mix, and translation (only chunks in
a known language other than English, or unknown text in another script, are sent to the model).
CPU only: fastText lid.176 by default, or lingua (`LanguageDetector`).
"""

from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING

from loguru import logger
from tqdm import tqdm

from cipher.datastores.postgres.repositories import PostgresEnrichmentRepository
from cipher.datastores.postgres.repositories.chunk_retrieval import PostgresChunkRetrievalRepository
from cipher.orchestration.language import detect_languages
from cipher.schemas.content.translation import LanguageDetector
from cipher.schemas.ingestion.enrichment import (
    DEFAULT_FILETYPE_GROUPS,
    TEXT_NATIVE_GROUPS,
    EnrichableType,
    EnrichmentType,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


async def _queue(session: "AsyncSession", dataset_id: str, filetype_groups: Sequence[str]) -> int:
    enrichments = PostgresEnrichmentRepository(session=session)
    count = 0
    for group in filetype_groups:
        queue = (
            enrichments.queue_enrichments_by_filter
            if group in TEXT_NATIVE_GROUPS
            else enrichments.queue_files_with_text
        )
        count += await queue(
            dataset_id=dataset_id, enrichment_type=EnrichmentType.LANGUAGE_DETECTION, filetype_group=group
        )
    await session.commit()
    return count


async def detect_language_workflow(
    session: "AsyncSession",
    dataset_id: str,
    *,
    filetype_groups: Sequence[str] = DEFAULT_FILETYPE_GROUPS[EnrichmentType.LANGUAGE_DETECTION],
    batch_size: int = 500,
    redetect: bool = False,
    detector: LanguageDetector | None = None,
) -> dict[str, int]:
    """Detect the language of a dataset's chunks, file by file.

    Args:
        session: Database session.
        dataset_id: Dataset to process.
        filetype_groups: Which kinds of file to read.
        batch_size: Files per batch.
        redetect: Re-detect every file and chunk, not only new ones (after a detector change).
        detector: Model to use; `LANGUAGE_DETECTOR` when not given.
    """
    enrichments = PostgresEnrichmentRepository(session=session)
    chunks = PostgresChunkRetrievalRepository(session=session)
    if redetect:
        await enrichments.requeue_dataset(dataset_id, EnrichmentType.LANGUAGE_DETECTION)
    await _queue(session, dataset_id, filetype_groups)
    pending = dict(
        enrichment_type=EnrichmentType.LANGUAGE_DETECTION, enrichable_type=EnrichableType.FILE, dataset_id=dataset_id
    )
    total = await enrichments.count_pending(**pending)
    counts = {"files": 0, "chunks": 0, "unknown": 0}
    languages: Counter[str] = Counter()
    with tqdm(total=total, desc="Detecting languages", unit=" file") as progress:
        while batch := await enrichments.get_pending_batch(batch_size=batch_size, **pending):
            await enrichments.mark_processing(enrichment_ids=[item.enrichment.id for item in batch])
            await session.commit()
            rows = await chunks.texts_for_files([item.resource["id"] for item in batch], missing_language=not redetect)
            detected = detect_languages([text for _, _, text in rows], detector=detector)
            await chunks.set_languages(
                {chunk_id: language for (_, chunk_id, _), language in zip(rows, detected, strict=False)}
            )
            await enrichments.mark_completed_batch([item.enrichment.id for item in batch])
            await session.commit()
            languages.update(language for language in detected if language)
            counts["files"] += len(batch)
            counts["chunks"] += len(rows)
            counts["unknown"] += sum(language is None for language in detected)
            progress.update(len(batch))
    logger.success(f"Languages for dataset {dataset_id}: {counts}, top: {languages.most_common(8)}")
    return {**counts, **{f"language_{code}": n for code, n in languages.most_common(8)}}
