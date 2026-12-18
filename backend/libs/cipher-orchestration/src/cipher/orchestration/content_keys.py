"""An analytic that reads only a text (or an image) runs once per text (image), whichever copy (file) queued it.

Work stays queued per file (status per dataset); before running, a step asks which of its texts some
copy has already been processed for, marks those files done, and runs the model on the rest -- once per
text, even when several copies sit in one batch. See docs/proposals/shared-content.md §10.4.
"""

from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.tables.enrichment import EnrichmentTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.schemas.ingestion.enrichment import EnrichmentType, ProcessingStatus


async def texts_done(session: AsyncSession, *, text_ids: Collection[str], enrichment_type: EnrichmentType) -> set[str]:
    """The texts a copy has already completed `enrichment_type` for (in any dataset)."""
    if not text_ids:
        return set()
    rows = await session.scalars(
        select(FileTable.text_id)
        .join(EnrichmentTable, EnrichmentTable.enrichable_id == FileTable.id)
        .where(
            FileTable.text_id.in_(list(text_ids)),
            EnrichmentTable.enrichment_type == enrichment_type,
            EnrichmentTable.status == ProcessingStatus.COMPLETED,
        )
        .distinct()
    )
    return {text_id for text_id in rows if text_id is not None}


async def images_done(session: AsyncSession, *, sha256s: Collection[str], enrichment_type: EnrichmentType) -> set[str]:
    """The images (by sha256) a copy has already completed `enrichment_type` for (in any dataset)."""
    if not sha256s:
        return set()
    rows = await session.scalars(
        select(FileTable.sha256)
        .join(EnrichmentTable, EnrichmentTable.enrichable_id == FileTable.id)
        .where(
            FileTable.sha256.in_(list(sha256s)),
            EnrichmentTable.enrichment_type == enrichment_type,
            EnrichmentTable.status == ProcessingStatus.COMPLETED,
        )
        .distinct()
    )
    return set(rows)
