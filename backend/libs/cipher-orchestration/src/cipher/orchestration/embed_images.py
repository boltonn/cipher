"""Image embedding workflow."""

import asyncio
import gc
import math
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from time import perf_counter
from typing import TYPE_CHECKING, Any, NamedTuple

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresImageRepository,
    PostgresLocationRepository,
)
from cipher.datastores.postgres.repositories.extracted_text import content_datasets
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.utils import engine_of
from cipher.orchestration.blank_images import BLANK_SKIP, is_flat, tag_blank_images
from cipher.orchestration.clip_tags import CLIP_SOURCE_PREFIX, CLIP_TAGS, ClipTagFilter
from cipher.orchestration.exif_location import exif_location_create
from cipher.orchestration.image_heads import DEFAULT_MIN_STORED_SCORE, write_head_scores
from cipher.orchestration.image_size import DEFAULT_MIN_IMAGE_SIDE, is_below_min_side
from cipher.orchestration.vector_indexes import sync_search_vector_indexes
from cipher.schemas.content.image import ImageCreate
from cipher.schemas.ingestion.enrichment import EnrichableType, EnrichmentType
from cipher.schemas.interaction.tag import TagTargetType
from cipher.utils.uri import read_bytes

if TYPE_CHECKING:
    from setfitcv.heads import TagHeads
    from setfitcv.model import CLIP
    from torch import Tensor

_EXECUTOR = ThreadPoolExecutor(max_workers=10)


class _PreparedImage(NamedTuple):
    pixel_values: "Tensor | None"
    """None when the image is under the minimum side."""
    metadata: dict[str, Any]
    is_flat: bool


def _sync_prepare_image(uri: str, preprocessor, min_image_side: int) -> _PreparedImage | Exception:
    """CPU worker: fetch and preprocess an image, and check whether it is flat."""
    from PIL import Image
    from setfitcv.utils import ImageMetadataExtractor

    from cipher.utils.images import upright

    try:
        img_bytes = read_bytes(uri)
        opened = Image.open(BytesIO(img_bytes))
        flat = is_flat(opened)
        img = upright(opened).convert("RGB")
        meta: dict[str, Any] = {"width": img.width, "height": img.height}
        exif_meta = ImageMetadataExtractor.extract_metadata(opened)
        if exif_meta:
            meta |= exif_meta
        if is_below_min_side(img, min_image_side):
            return _PreparedImage(pixel_values=None, metadata=meta, is_flat=flat)
        pixel_values = preprocessor(images=img, return_tensors="pt")["pixel_values"]
        return _PreparedImage(pixel_values=pixel_values, metadata=meta, is_flat=flat)
    except Exception as e:
        return e


async def _store_blank_images(session: "AsyncSession", *, blank: list[tuple[dict, dict[str, Any]]]) -> None:
    """Keep blank images' size and EXIF (`image` row, location) without an embedding; `blank` is (file, metadata)."""
    if not blank:
        return
    image_repo = PostgresImageRepository(session=session)
    metadata = {file["sha256"]: meta for file, meta in blank}
    embedded = await image_repo.get_embeddings(list(metadata))
    await image_repo.upsert_image_batch(
        [ImageCreate(id=sha256, **meta) for sha256, meta in metadata.items() if sha256 not in embedded]
    )
    await session.commit()
    if embedded:
        await content_datasets(session, sha256s=list(embedded))
    locations = [
        location
        for file, meta in blank
        if (location := exif_location_create(meta, file_id=file["id"], dataset_id=file["dataset_id"]))
    ]
    if locations:
        await PostgresLocationRepository(session=session).upsert_file_locations(rows=locations)
        await session.commit()
    await PostgresTagRepository(session).refresh(target_type=TagTargetType.CONTENT, target_ids=list(metadata))


async def _producer(
    queue: asyncio.Queue,
    session: "AsyncSession",
    batch_size: int,
    dataset_id: str | None,
    preprocessor,
    min_image_side: int,
):
    """Producer: fetch and prepare image batches."""
    from torch import cat as concat

    while True:
        enrichment_repo = PostgresEnrichmentRepository(session=session)
        batch = await enrichment_repo.get_pending_batch(
            enrichment_type=EnrichmentType.IMAGE_EMBEDDING,
            enrichable_type=EnrichableType.FILE,
            batch_size=batch_size,
            dataset_id=dataset_id,
            filetype_group_filter="image",
        )

        if not batch:
            await queue.put(None)
            break

        await enrichment_repo.mark_processing(enrichment_ids=[item.enrichment.id for item in batch])
        await session.commit()

        loop = asyncio.get_event_loop()
        tasks = [
            loop.run_in_executor(
                _EXECUTOR,
                _sync_prepare_image,
                item.resource["uri"],
                preprocessor,
                min_image_side,
            )
            for item in batch
        ]
        results = await asyncio.gather(*tasks)

        blank = await tag_blank_images(
            session,
            flat={
                item.resource["sha256"]: res.is_flat
                for item, res in zip(batch, results, strict=True)
                if isinstance(res, _PreparedImage)
            },
        )
        tensor_list, metadata_list, items = [], [], []
        blank_files: list[tuple[dict, dict[str, Any]]] = []
        failed: dict[str, str | BaseException] = {}
        skipped: dict[str, str] = {}
        for item, res in zip(batch, results, strict=True):
            if isinstance(res, Exception):
                failed[item.enrichment.id] = res
            elif item.resource["sha256"] in blank:
                skipped[item.enrichment.id] = BLANK_SKIP
                blank_files.append((item.resource, res.metadata))
            elif res.pixel_values is None:
                skipped[item.enrichment.id] = f"image under {min_image_side}px"
            else:
                tensor_list.append(res.pixel_values)
                metadata_list.append(res.metadata)
                items.append(item)

        await _store_blank_images(session, blank=blank_files)
        await enrichment_repo.mark_skipped(skipped)
        await enrichment_repo.mark_failed(failed)
        await session.commit()

        if tensor_list:
            await queue.put((concat(tensor_list, dim=0), metadata_list, items))


async def _consumer(
    queue: asyncio.Queue,
    session: "AsyncSession",
    model: "CLIP",
    commit_batch_size: int,
    stats: dict,
    heads: "TagHeads | None" = None,
):
    """Consumer: run inference (plus tag heads, in the same GPU pass, when given) and commit results."""
    clip_filters = await asyncio.to_thread(lambda: [ClipTagFilter.from_model(model, tag=tag) for tag in CLIP_TAGS])
    pending_imgs, pending_locs, pending_data = [], [], []
    pending_scores: dict[str, dict[str, float]] = {}

    while True:
        batch_data = await queue.get()
        if batch_data is None:
            if pending_imgs:
                await _flush_to_db(
                    session, pending_imgs, pending_locs, pending_data, clip_filters, heads, pending_scores
                )
            queue.task_done()
            break

        tensors, metas, items = batch_data

        start_inf = perf_counter()
        if heads is None:
            embeddings = await asyncio.to_thread(model.embed_imgs_batch, tensors)
        else:
            embeddings, scores = await asyncio.to_thread(model.embed_and_score_imgs_batch, tensors, heads)
            for item, row in zip(items, scores, strict=True):
                pending_scores[item.resource["sha256"]] = {
                    t: s for t, s in row.items() if s >= DEFAULT_MIN_STORED_SCORE
                }
        inf_ms = int((perf_counter() - start_inf) * 1000)

        for item, meta, emb in zip(items, metas, embeddings, strict=True):
            pending_imgs.append(
                ImageCreate(
                    id=item.resource["sha256"],
                    embedding=emb,
                    embedding_model=model.model_dir.name,
                    **meta,
                )
            )
            location = exif_location_create(
                meta, file_id=item.resource["id"], dataset_id=item.resource.get("dataset_id")
            )
            if location is not None:
                pending_locs.append(location)

        pending_data.append([i.enrichment.id for i in items])
        stats["count"] += len(items)

        if len(pending_imgs) >= commit_batch_size:
            await _flush_to_db(session, pending_imgs, pending_locs, pending_data, clip_filters, heads, pending_scores)
            pending_imgs.clear()
            pending_locs.clear()
            pending_data.clear()
            pending_scores.clear()
            gc.collect()

        queue.task_done()
        logger.info(f"Batch: {len(items)} images in {inf_ms}ms (Total: {stats['count']})")


async def _flush_to_db(
    session: "AsyncSession",
    images: list[ImageCreate],
    locations,
    data,
    clip_filters: list[ClipTagFilter],
    heads=None,
    scores=None,
):
    """Write embeddings, their `CLIP_TAGS` scores, EXIF locations, enrichment status and tag head scores to DB."""
    img_repo = PostgresImageRepository(session)
    loc_repo = PostgresLocationRepository(session)
    enr_repo = PostgresEnrichmentRepository(session)

    done = [idx for ids in data for idx in ids]

    # Two pending files can share a sha256 (identical image content at different
    # paths) and land in the same flush -- Postgres rejects an upsert batch that
    # targets the same conflict key twice, so keep one ImageCreate per id.
    unique_images = list({img.id: img for img in images}.values())
    await img_repo.upsert_image_batch(images=unique_images)
    await PostgresTagRepository(session).replace_scores(
        target_type=TagTargetType.CONTENT,
        target_ids=[image.id for image in unique_images],
        scores={
            clip_filter.tag: {image.id: clip_filter.score(image.embedding or []) for image in unique_images}
            for clip_filter in clip_filters
        },
        model=clip_filters[0].model_name,
        replaces=CLIP_SOURCE_PREFIX,
    )
    await session.commit()
    if locations:
        await loc_repo.upsert_file_locations(rows=locations)
        await session.commit()
    await enr_repo.mark_completed_batch(enrichment_ids=done)
    await session.commit()
    if heads is not None and scores:
        image_ids = list(scores)
        await write_head_scores(session, heads=heads, image_ids=image_ids, scores=[scores[i] for i in image_ids])


async def embed_images(
    session: "AsyncSession",
    model: "CLIP",
    batch_size: int = 32,
    commit_batch_size: int = 128,
    dataset_id: str | None = None,
    heads: "TagHeads | None" = None,
    min_image_side: int = DEFAULT_MIN_IMAGE_SIDE,
) -> int:
    """Run image embedding pipeline, returning the number of images processed.

    With `heads`, every image is also scored by the tag heads in the same GPU pass.
    """
    if heads is not None and heads.embedding_model != model.model_dir.name:
        raise ValueError(
            f"Tag heads were trained on {heads.embedding_model!r} embeddings, not {model.model_dir.name!r}"
        )
    total = await PostgresEnrichmentRepository(session).count_pending(
        enrichment_type=EnrichmentType.IMAGE_EMBEDDING, enrichable_type=EnrichableType.FILE, dataset_id=dataset_id
    )
    commit_batch_size = min(commit_batch_size, math.ceil(total / 4))  # a small run shows its pace too
    stats = {"count": 0}
    start_time = perf_counter()
    queue = asyncio.Queue(maxsize=4)

    # _producer and _consumer run concurrently via gather, so each needs its
    # own AsyncSession -- a single session isn't safe for concurrent use and
    # will corrupt its transaction state under interleaved commits/queries.
    engine = engine_of(session)
    async with AsyncSession(engine, expire_on_commit=False) as producer_session:  # noqa: SIM117
        async with AsyncSession(engine, expire_on_commit=False) as consumer_session:
            await asyncio.gather(
                _producer(queue, producer_session, batch_size, dataset_id, model.img_preprocessor, min_image_side),
                _consumer(queue, consumer_session, model, commit_batch_size, stats, heads),
            )

    total_time = int((perf_counter() - start_time) * 1000)
    logger.success(f"Processed {stats['count']} images in {total_time}ms")
    return stats["count"]


async def queue_image_enrichments(
    session: "AsyncSession",
    dataset_id: str,
) -> None:
    """Queue image embedding enrichments for a dataset."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    await enrichment_repo.queue_enrichments_by_filter(
        dataset_id=dataset_id,
        enrichment_type=EnrichmentType.IMAGE_EMBEDDING,
        filetype_group="image",
    )
    await session.commit()


async def get_embedding_stats(
    session: "AsyncSession",
    dataset_id: str | None = None,
) -> dict:
    """Get enrichment stats for image embeddings."""
    enr_repo = PostgresEnrichmentRepository(session=session)
    return await enr_repo.get_enrichment_stats(
        enrichable_type=EnrichableType.FILE,
        dataset_id=dataset_id,
        enrichment_type=EnrichmentType.IMAGE_EMBEDDING,
    )


async def retry_failed_embeddings(
    session: "AsyncSession",
    dataset_id: str | None = None,
) -> int:
    """Reset failed enrichments back to pending."""
    enr_repo = PostgresEnrichmentRepository(session=session)
    count = await enr_repo.retry_failed_enrichments(
        enrichment_type=EnrichmentType.IMAGE_EMBEDDING,
        enrichable_type=EnrichableType.FILE,
        dataset_id=dataset_id,
    )
    await session.commit()
    return count


async def dedupe_pending_embeddings(
    session: "AsyncSession",
    dataset_id: str | None = None,
    batch_size: int = 100,
) -> int:
    """Resolve pending embeddings whose content has already been embedded.

    Cheap pre-pass: `Image` is keyed by sha256, so a pending file whose content
    was already embedded (by any file, any dataset) already shares that row --
    there's nothing to write but the new file's dataset (`dataset_ids`), and the enrichment is complete. Content
    without a match is left pending for `embed_images` to process normally.
    """
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    image_repo = PostgresImageRepository(session=session)

    total = 0
    while True:
        batch = await enrichment_repo.get_pending_batch(
            enrichment_type=EnrichmentType.IMAGE_EMBEDDING,
            enrichable_type=EnrichableType.FILE,
            batch_size=batch_size,
            dataset_id=dataset_id,
            filetype_group_filter="image",
        )
        if not batch:
            break

        resolved, sha256s = [], []
        for item in batch:
            existing = await image_repo.get_image_by_id(item.resource["sha256"])
            if existing is not None and existing.embedding is not None:
                resolved.append(item.enrichment.id)
                sha256s.append(item.resource["sha256"])

        if resolved:
            await content_datasets(session, sha256s=sha256s)
            await enrichment_repo.mark_completed_batch(resolved)
            total += len(resolved)
            logger.info(f"Deduped {len(resolved)} image embeddings from existing content")

        # Always commit, even with nothing resolved: get_pending_batch's FOR
        # UPDATE SKIP LOCKED holds a lock on the whole batch until commit/
        # rollback, so skipping this when resolved is empty would leave
        # unresolved rows locked for the rest of the session's lifetime --
        # invisible to any other session's SKIP LOCKED scan, including
        # embed_images's own producer/consumer sessions right after this.
        await session.commit()

        if len(resolved) < len(batch):
            # Remaining pending items are genuinely new content; stop here
            # rather than re-fetching the same unresolved rows forever.
            break

    return total


async def embed_images_workflow(
    session: "AsyncSession",
    model: "CLIP",
    dataset_id: str,
    batch_size: int = 32,
    commit_batch_size: int = 128,
    heads: "TagHeads | None" = None,
    min_image_side: int = DEFAULT_MIN_IMAGE_SIDE,
) -> int:
    """Queue, dedupe, then embed (and optionally tag-score) a dataset's images. Returns images run through CLIP."""
    await queue_image_enrichments(session=session, dataset_id=dataset_id)
    await dedupe_pending_embeddings(session=session, dataset_id=dataset_id)
    count = await embed_images(
        session=session,
        model=model,
        batch_size=batch_size,
        commit_batch_size=commit_batch_size,
        dataset_id=dataset_id,
        heads=heads,
        min_image_side=min_image_side,
    )
    await sync_search_vector_indexes(engine_of(session), table="image", dataset_id=dataset_id)
    return count
