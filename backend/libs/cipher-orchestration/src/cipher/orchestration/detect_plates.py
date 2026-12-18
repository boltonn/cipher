"""License plates in a dataset's photos (`cipher detect-plates`, `pyalpr`).

Each plate read becomes a `license_plate` selector mention on the image, boxed on the plate. A
confident read is resolved to its selector entity; a suggestion (below `PYALPR__CONFIDENT`, or a
close-up with no vehicle in frame) stays unresolved for an analyst. The text must pass pyselectors'
plate check either way. Vehicles are not created: an analyst makes one from a plate when it matters.
"""

from io import BytesIO
from time import perf_counter
from typing import TYPE_CHECKING

from loguru import logger
from pyselectors import normalize_selector
from sqlalchemy import exists, select
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresEntityRepository,
    PostgresImageRepository,
    PostgresMentionRepository,
)
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.orchestration.detect_faces import _get_or_create_image
from cipher.orchestration.image_size import DEFAULT_MIN_IMAGE_SIDE, is_below_min_side
from cipher.schemas.graph.mention import MentionCreate, MentionedType
from cipher.schemas.graph.ontology import EntityType, SelectorType
from cipher.schemas.ingestion.enrichment import EnrichableType, EnrichmentType
from cipher.utils.uri import read_bytes

if TYPE_CHECKING:
    from pyalpr.reader import PlateFinder, PlateRead
    from sqlalchemy.ext.asyncio import AsyncSession

EXTRACTOR = "alpr"
MODEL = "yolo26s+yolo-v9-t-384+cct-s-v2-global"


async def queue_plate_detection_enrichments(session: "AsyncSession", dataset_id: str) -> int:
    """Queue plate detection for a dataset's image files."""
    count = await PostgresEnrichmentRepository(session=session).queue_enrichments_by_filter(
        dataset_id=dataset_id, enrichment_type=EnrichmentType.PLATE_DETECTION, filetype_group="image"
    )
    await session.commit()
    return count


def _box(read: "PlateRead", width: int, height: int) -> dict[str, float]:
    """The plate box normalized to the photo (the shape face boxes use)."""
    box = read.plate_box
    return {"x": box.x1 / width, "y": box.y1 / height, "width": box.width / width, "height": box.height / height}


def _context(read: "PlateRead") -> str:
    """What the mention shows beside the plate: the vehicle and the OCR's region guess."""
    parts = [read.vehicle_class or "close-up, no vehicle in frame", read.region]
    return " · ".join(p for p in parts if p)


async def _already_read(session: "AsyncSession", *, dataset_id: str, image_id: str) -> bool:
    return bool(
        await session.scalar(
            select(
                exists().where(
                    MentionTable.dataset_ids.contains([dataset_id]),
                    MentionTable.mentioned_id == image_id,
                    MentionTable.selector_type == SelectorType.LICENSE_PLATE,
                )
            )
        )
    )


async def detect_plates(
    session: "AsyncSession",
    finder: "PlateFinder",
    *,
    dataset_id: str | None = None,
    batch_size: int = 25,
    limit: int | None = None,
    min_image_side: int = DEFAULT_MIN_IMAGE_SIDE,
) -> int:
    """Read plates in pending image files; returns files processed. `limit` stops after that many (a sample)."""
    from PIL import Image as PILImage, ImageOps

    enrichments = PostgresEnrichmentRepository(session=session)
    images = PostgresImageRepository(session=session)
    mentions = PostgresMentionRepository(session=session)
    entities = PostgresEntityRepository(session=session)
    selector_ids: dict[tuple[str, str], str] = {}

    pending = await enrichments.count_pending(
        enrichment_type=EnrichmentType.PLATE_DETECTION,
        enrichable_type=EnrichableType.FILE,
        dataset_id=dataset_id,
        filetype_group_filter="image",
    )
    total = min(pending, limit) if limit else pending
    start = perf_counter()
    processed = confident = suggested = 0
    with tqdm(total=total, desc="Plates") as progress:
        while processed < total:
            batch = await enrichments.get_pending_batch(
                enrichment_type=EnrichmentType.PLATE_DETECTION,
                enrichable_type=EnrichableType.FILE,
                batch_size=min(batch_size, total - processed),
                dataset_id=dataset_id,
                filetype_group_filter="image",
            )
            if not batch:
                break
            await enrichments.mark_processing([item.enrichment.id for item in batch])
            await session.commit()

            completed, skipped, failed, new_mentions = [], [], {}, []
            for item in batch:
                resource = item.resource
                try:
                    # Upright as the viewer shows it, so the plate boxes land where face boxes do.
                    photo = ImageOps.exif_transpose(PILImage.open(BytesIO(read_bytes(resource["uri"])))).convert("RGB")
                    if is_below_min_side(photo, min_image_side):
                        skipped.append(item.enrichment.id)
                        continue
                    image = await _get_or_create_image(images, resource["id"], resource["sha256"], photo)
                    if await _already_read(session, dataset_id=resource["dataset_id"], image_id=image.id):
                        completed.append(item.enrichment.id)
                        continue
                    for read in finder.find(photo):
                        value, attributes = normalize_selector(SelectorType.LICENSE_PLATE, read.text)
                        if value is None:
                            continue
                        entity_id = None
                        if read.is_confident:
                            key = (resource["dataset_id"], value)
                            if key not in selector_ids:
                                entity, _ = await entities.get_or_create_selector(
                                    dataset_ids=[resource["dataset_id"]],
                                    selector_type=SelectorType.LICENSE_PLATE,
                                    raw_value=read.text,
                                    normalized_value=value,
                                    display_name=value,
                                    attributes=attributes or None,
                                )
                                selector_ids[key] = entity.id
                            entity_id = selector_ids[key]
                            confident += 1
                        else:
                            suggested += 1
                        new_mentions.append(
                            MentionCreate(
                                dataset_ids=[resource["dataset_id"]],
                                entity_id=entity_id,
                                mentioned_type=MentionedType.IMAGE,
                                mentioned_id=image.id,
                                file_id=resource["id"],
                                surface_text=read.text,
                                entity_type=EntityType.SELECTOR,
                                entity_attribute="value",
                                selector_type=SelectorType.LICENSE_PLATE,
                                normalized_value=value,
                                bounding_box=_box(read, photo.width, photo.height),
                                context=_context(read),
                                extractor=EXTRACTOR,
                                extraction_model=MODEL,
                                extraction_confidence=round(read.confidence, 4),
                            )
                        )
                    completed.append(item.enrichment.id)
                except Exception as error:
                    logger.exception(f"Plate detection failed for file {resource['id']}")
                    failed[item.enrichment.id] = error
            if new_mentions:
                await mentions.add_mentions_batch(new_mentions)
            await enrichments.mark_skipped(dict.fromkeys(skipped, f"image under {min_image_side}px"))
            await enrichments.mark_completed_batch(completed)
            await enrichments.mark_failed(failed)
            await session.commit()
            processed += len(batch)
            progress.update(len(batch))

    seconds = perf_counter() - start
    logger.success(f"Plates: {processed} photos, {confident} read, {suggested} suggested, in {seconds:.1f}s")
    return processed


async def detect_plates_workflow(
    session: "AsyncSession",
    finder: "PlateFinder",
    *,
    dataset_id: str,
    batch_size: int = 25,
    limit: int | None = None,
    min_image_side: int = DEFAULT_MIN_IMAGE_SIDE,
) -> int:
    """Queue then run plate detection for a dataset."""
    await queue_plate_detection_enrichments(session=session, dataset_id=dataset_id)
    return await detect_plates(
        session, finder, dataset_id=dataset_id, batch_size=batch_size, limit=limit, min_image_side=min_image_side
    )
