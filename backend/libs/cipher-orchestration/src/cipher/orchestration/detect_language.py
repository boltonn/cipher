"""Language detection (`language_detection`): the language of every chunk, as `chunk.language`.

Per chunk, not per file: one email can be an English subject, a Russian body and an English
footer. Chunks belong to a text shared by every copy, so each text is detected once: a copy whose
text is already detected costs one lookup. The text's own language (`extracted_text.language`) is the
one most of its characters are in. Feeds the search language filter, a file's language mix, and translation (only chunks in
a known language other than English, or unknown text in another script, are sent to the model).
CPU only: fastText lid.176 by default, or lingua (`LanguageDetector`).
"""

import math
from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from loguru import logger
from sqlalchemy import text
from tqdm import tqdm

from cipher.datastores.postgres.repositories import PostgresEnrichmentRepository, PostgresExtractedTextRepository
from cipher.datastores.postgres.repositories.chunk_retrieval import PostgresChunkRetrievalRepository
from cipher.orchestration.language import detect_languages
from cipher.schemas.content.translation import LanguageDetector
from cipher.schemas.ingestion.enrichment import (
    DEFAULT_FILETYPE_GROUPS,
    EnrichableType,
    EnrichmentType,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


async def _set_text_languages(session: "AsyncSession", *, text_ids: list[str]) -> None:
    """Each text's language: the one most of its characters are in, from its chunks."""
    await session.execute(
        text(
            "UPDATE extracted_text t SET language = d.language FROM ("
            "SELECT DISTINCT ON (text_id) text_id, language FROM chunk "
            "WHERE text_id = ANY(cast(:t AS text[])) AND language IS NOT NULL AND NOT is_summary "
            "GROUP BY text_id, language ORDER BY text_id, sum(end_offset - start_offset) DESC, language) d "
            "WHERE t.id = d.text_id AND t.language IS DISTINCT FROM d.language"
        ),
        {"t": text_ids},
    )


async def _queue(session: "AsyncSession", dataset_id: str, filetype_groups: Sequence[str]) -> int:
    enrichments = PostgresEnrichmentRepository(session=session)
    count = 0
    for group in filetype_groups:
        queue = enrichments.queue_text_readers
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
    texts = PostgresExtractedTextRepository(session=session)
    if redetect:
        await enrichments.requeue_dataset(dataset_id, EnrichmentType.LANGUAGE_DETECTION)
    await _queue(session, dataset_id, filetype_groups)
    pending: dict[str, Any] = dict(
        enrichment_type=EnrichmentType.LANGUAGE_DETECTION, enrichable_type=EnrichableType.FILE, dataset_id=dataset_id
    )
    total = await enrichments.count_pending(**pending)
    batch_size = min(batch_size, math.ceil(total / 4) or 1)  # a small run shows its pace apart from its start-up too
    counts = {"files": 0, "chunks": 0, "unknown": 0}
    languages: Counter[str] = Counter()
    with tqdm(total=total, desc="Detecting languages", unit=" file") as progress:
        while batch := await enrichments.get_pending_batch(batch_size=batch_size, **pending):
            await enrichments.mark_processing(enrichment_ids=[item.enrichment.id for item in batch])
            await session.commit()
            text_ids = await texts.get_text_ids([item.resource["id"] for item in batch])
            rows = await chunks.texts_for(sorted(set(text_ids.values())), missing_language=not redetect)
            detected = detect_languages([text for _, _, text in rows], detector=detector)
            await chunks.set_languages(
                {chunk_id: language for (_, chunk_id, _), language in zip(rows, detected, strict=False)}
            )
            await _set_text_languages(session, text_ids=sorted(set(text_ids.values())))
            await enrichments.mark_completed_batch([item.enrichment.id for item in batch])
            await session.commit()
            languages.update(language for language in detected if language)
            counts["files"] += len(batch)
            counts["chunks"] += len(rows)
            counts["unknown"] += sum(language is None for language in detected)
            progress.update(len(batch))
    logger.success(f"Languages for dataset {dataset_id}: {counts}, top: {languages.most_common(8)}")
    return {**counts, **{f"language_{code}": n for code, n in languages.most_common(8)}}
