"""Face detection workflow.

Depends only on `File` rows existing (any image-type file that's been
ingested), not on the CLIP image-embedding pipeline having run. A bare
`Image` metadata row (width/height, no embedding) is created on demand from
whichever file is processed first; `IMAGE_EMBEDDING` fills in the embedding
independently, whenever it runs.

Uses the same producer/consumer split as `embed_images`: a thread pool
fetches and decodes images concurrently (I/O-bound) while the consumer runs
inference on whatever batch is ready (CPU/GPU-bound), so fetch latency for
the next batch overlaps with inference on the current one. The consumer runs
`INFER_CONCURRENCY` images through the model at once in threads; database work
stays sequential on its one session.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from time import perf_counter
from typing import TYPE_CHECKING

import numpy as np
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from tqdm import tqdm

from cipher.datastores.postgres.repositories import (
    PostgresEnrichmentRepository,
    PostgresFaceRepository,
    PostgresImageRepository,
)
from cipher.datastores.postgres.repositories.extracted_text import content_datasets
from cipher.datastores.postgres.utils import engine_of
from cipher.orchestration.blank_images import BLANK_SKIP, is_flat, tag_blank_images
from cipher.orchestration.image_size import DEFAULT_MIN_IMAGE_SIDE, is_below_min_side
from cipher.schemas.content.image import ImageCreate
from cipher.schemas.identity.face import FaceAnnotation, face_annotation_to_face_create
from cipher.schemas.ingestion.enrichment import EnrichableType, EnrichmentType
from cipher.utils.uri import read_bytes

if TYPE_CHECKING:
    from face.api.deps import AsyncInsightFaceModel
    from PIL.Image import Image as PILImage

_EXECUTOR = ThreadPoolExecutor(max_workers=10)
# Images in the face model at once: onnxruntime releases the GIL, so threads overlap one image's CPU work
# (alignment, quality) with another's GPU calls -- 23.5 -> 40 images/s on an RTX 3090 for group photos
INFER_CONCURRENCY = 4


async def queue_face_detection_enrichments(
    session: "AsyncSession",
    dataset_id: str,
) -> int:
    """Queue face detection enrichments for a dataset's image files."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    count = await enrichment_repo.queue_enrichments_by_filter(
        dataset_id=dataset_id,
        enrichment_type=EnrichmentType.FACE_DETECTION,
        filetype_group="image",
    )
    await session.commit()
    return count


async def _get_or_create_image(image_repo: PostgresImageRepository, file_id: str, sha256: str, img: "PILImage"):
    """Fetch this file's Image row (keyed by content hash).

    Creates a bare (embedding-less) one if needed. Never writes to an existing row, so
    it can't clobber an embedding that the CLIP pipeline has already computed.
    """
    image = await image_repo.get_image_by_id(sha256)
    if image is not None:
        return image
    return await image_repo.upsert_image(ImageCreate(id=sha256, width=img.width, height=img.height), file_id=file_id)


def _sync_load_image(uri: str) -> tuple["PILImage", bool]:
    """CPU worker: fetch and decode an image, and whether it is flat."""
    from PIL import Image

    from cipher.utils.images import open_upright

    data = read_bytes(uri)
    upright = open_upright(data)
    return upright, is_flat(upright) and is_flat(Image.open(BytesIO(data)))


async def _producer(
    queue: asyncio.Queue,
    session: "AsyncSession",
    batch_size: int,
    dataset_id: str | None,
    min_image_side: int,
):
    """Producer: fetch pending batches and decode images concurrently; small and blank images are skipped."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)

    while True:
        batch = await enrichment_repo.get_pending_batch(
            enrichment_type=EnrichmentType.FACE_DETECTION,
            enrichable_type=EnrichableType.FILE,
            batch_size=batch_size,
            dataset_id=dataset_id,
            filetype_group_filter="image",
        )
        if not batch:
            await queue.put(None)
            break

        await enrichment_repo.mark_processing([item.enrichment.id for item in batch])
        await session.commit()

        loop = asyncio.get_event_loop()
        tasks = [loop.run_in_executor(_EXECUTOR, _sync_load_image, item.resource["uri"]) for item in batch]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        blank = await tag_blank_images(
            session,
            flat={
                item.resource["sha256"]: res[1]
                for item, res in zip(batch, results, strict=True)
                if not isinstance(res, BaseException)
            },
        )
        images, items = [], []
        skipped: dict[str, str] = {}
        fetch_failed: dict[str, str | BaseException] = {}
        for item, res in zip(batch, results, strict=True):
            if isinstance(res, BaseException):
                logger.warning(f"Failed to fetch image for file {item.resource['id']}: {res}")
                fetch_failed[item.enrichment.id] = res
            elif item.resource["sha256"] in blank:
                skipped[item.enrichment.id] = BLANK_SKIP
            elif is_below_min_side(res[0], min_image_side):
                skipped[item.enrichment.id] = f"image under {min_image_side}px"
            else:
                images.append(res[0])
                items.append(item)
        await enrichment_repo.mark_skipped(skipped)
        await session.commit()

        await queue.put((images, items, fetch_failed, len(skipped)))


async def _detect(model: "AsyncInsightFaceModel", img: "PILImage", *, gate: asyncio.Semaphore) -> list[FaceAnnotation]:
    async with gate:
        return await model.infer_async(img)


async def _consumer(
    queue: asyncio.Queue,
    session: "AsyncSession",
    model: "AsyncInsightFaceModel",
    progress: tqdm,
) -> int:
    """Consumer: run inference one image at a time (InsightFace has no batch API) and commit results."""
    image_repo = PostgresImageRepository(session=session)
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    face_repo = PostgresFaceRepository(session=session)

    # Faces are keyed by content hash (image_id == sha256), not by file. Track
    # which images this run has already detected so N pending files sharing one
    # content hash don't each append a full set of faces to the same image row.
    seen_image_ids: set[str] = set()

    gate = asyncio.Semaphore(INFER_CONCURRENCY)
    total = 0
    while True:
        batch_data = await queue.get()
        if batch_data is None:
            queue.task_done()
            break

        images, items, failed, skipped = batch_data
        progress.update(len(failed) + skipped)

        completed, new_faces, todo, shared = [], [], [], []
        for item, img in zip(items, images, strict=True):
            file_id = item.resource["id"]
            try:
                image = await _get_or_create_image(image_repo, file_id, item.resource["sha256"], img)
                if image.id in seen_image_ids or await face_repo.image_has_faces(image.id):
                    # Content already detected (this run or a prior one) -- the
                    # faces are shared, so this file only adds its dataset to them.
                    completed.append(item.enrichment.id)
                    shared.append(image.id)
                    progress.update(1)
                    continue
                seen_image_ids.add(image.id)
                todo.append((item, image.id, img))
            except Exception as e:
                logger.exception(f"Face detection failed for file {file_id}")
                failed[item.enrichment.id] = e
                progress.update(1)

        outcomes = await asyncio.gather(*(_detect(model, img, gate=gate) for _, _, img in todo), return_exceptions=True)
        for (item, image_id, _), outcome in zip(todo, outcomes, strict=True):
            if isinstance(outcome, BaseException):
                logger.opt(exception=outcome).error(f"Face detection failed for file {item.resource['id']}")
                failed[item.enrichment.id] = outcome
                seen_image_ids.discard(image_id)
            else:
                new_faces.extend(
                    face_annotation_to_face_create(
                        annotation,
                        image_id=image_id,
                        detector_model="insightface-buffalo_l",
                        embedding_model="insightface-buffalo_l",
                    )
                    for annotation in outcome
                )
                completed.append(item.enrichment.id)
            progress.update(1)

        if new_faces:
            await face_repo.add_faces_batch(new_faces)
            # Faces resembling one an analyst marked "not a face" (the same cat) are rejected on arrival.
            await face_repo.auto_reject_similar(image_ids=list({face.image_id for face in new_faces}))
        await content_datasets(session, sha256s=shared)
        await enrichment_repo.mark_completed_batch(completed)
        await enrichment_repo.mark_failed(failed)
        await session.commit()

        total += len(completed)
        queue.task_done()

    return total


async def detect_faces(
    session: "AsyncSession",
    model: "AsyncInsightFaceModel",
    dataset_id: str | None = None,
    batch_size: int = 25,
    min_image_side: int = DEFAULT_MIN_IMAGE_SIDE,
) -> int:
    """Run face detection over pending files, returning the number processed."""
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    pending_count = await enrichment_repo.count_pending(
        enrichment_type=EnrichmentType.FACE_DETECTION,
        enrichable_type=EnrichableType.FILE,
        dataset_id=dataset_id,
    )

    start_time = perf_counter()
    queue = asyncio.Queue(maxsize=4)

    # _producer and _consumer run concurrently via gather, so each needs its
    # own AsyncSession -- a single session isn't safe for concurrent use and
    # will corrupt its transaction state under interleaved commits/queries.
    engine = engine_of(session)
    async with AsyncSession(engine, expire_on_commit=False) as producer_session:  # noqa: SIM117
        async with AsyncSession(engine, expire_on_commit=False) as consumer_session:
            with tqdm(total=pending_count, desc="Detecting faces") as progress:
                _, total = await asyncio.gather(
                    _producer(queue, producer_session, batch_size, dataset_id, min_image_side),
                    _consumer(queue, consumer_session, model, progress),
                )

    total_time = int((perf_counter() - start_time) * 1000)
    logger.success(f"Face detection complete: {total} files in {total_time}ms")
    return total


async def dedupe_pending_face_detections(
    session: "AsyncSession",
    dataset_id: str | None = None,
    batch_size: int = 100,
) -> int:
    """Resolve pending face detections whose content has already been processed.

    Cheap pre-pass: `Image`/`Face` are keyed off content hash (`image_id` is
    the sha256), so a pending file whose content already has faces detected
    already shares them -- only the new file's dataset is added (`dataset_ids`)
    and the enrichment marked complete. Content without a match (or not yet embedded/detected at all)
    is left pending for `detect_faces`.
    """
    enrichment_repo = PostgresEnrichmentRepository(session=session)
    image_repo = PostgresImageRepository(session=session)
    face_repo = PostgresFaceRepository(session=session)

    total = 0
    while True:
        batch = await enrichment_repo.get_pending_batch(
            enrichment_type=EnrichmentType.FACE_DETECTION,
            enrichable_type=EnrichableType.FILE,
            batch_size=batch_size,
            dataset_id=dataset_id,
            filetype_group_filter="image",
        )
        if not batch:
            break

        resolved, sha256s = [], []
        for item in batch:
            image = await image_repo.get_image_by_id(item.resource["sha256"])
            if image is None:
                continue
            faces = await face_repo.get_faces_with_embeddings_by_image(image.id)
            if faces:
                resolved.append(item.enrichment.id)
                sha256s.append(image.id)

        if resolved:
            await content_datasets(session, sha256s=sha256s)
            await enrichment_repo.mark_completed_batch(resolved)
            total += len(resolved)
            logger.info(f"Deduped face detection for {len(resolved)} files from existing content")

        # Always commit, even with nothing resolved: get_pending_batch's FOR
        # UPDATE SKIP LOCKED holds a lock on the whole batch until commit/
        # rollback, so skipping this when resolved is empty would leave
        # unresolved rows locked for the rest of the session's lifetime --
        # invisible to any other session's SKIP LOCKED scan, including
        # detect_faces's own producer/consumer sessions right after this.
        await session.commit()

        if len(resolved) < len(batch):
            # Remaining pending items are genuinely new content; stop here
            # rather than re-fetching the same unresolved rows forever.
            break

    return total


async def detect_faces_workflow(
    session: "AsyncSession",
    model: "AsyncInsightFaceModel",
    dataset_id: str,
    batch_size: int = 25,
    min_image_side: int = DEFAULT_MIN_IMAGE_SIDE,
) -> int:
    """Queue, dedupe, then run face detection for a dataset, returning files processed."""
    await queue_face_detection_enrichments(session=session, dataset_id=dataset_id)
    await dedupe_pending_face_detections(session=session, dataset_id=dataset_id)
    return await detect_faces(
        session=session, model=model, dataset_id=dataset_id, batch_size=batch_size, min_image_side=min_image_side
    )


async def get_face_detection_stats(
    session: "AsyncSession",
    dataset_id: str | None = None,
) -> dict:
    """Get enrichment stats for face detection."""
    enr_repo = PostgresEnrichmentRepository(session=session)
    return await enr_repo.get_enrichment_stats(
        enrichable_type=EnrichableType.FILE,
        dataset_id=dataset_id,
        enrichment_type=EnrichmentType.FACE_DETECTION,
    )


_LANDMARK_KEYS = {"left_eye": "lefteye", "right_eye": "righteye", "nose_tip": "nose"}


def _stored_face_quality(image, bounding_box: dict, landmarks: list[dict], confidence: float | None) -> float:
    """Quality of a stored face from its saved bbox/landmarks (no re-detection)."""
    from face.utils.quality import face_quality

    points = {f"{_LANDMARK_KEYS[p['label']]}_x": p["x"] for p in landmarks if p.get("label") in _LANDMARK_KEYS}
    return face_quality(
        image=np.asarray(image),
        bbox={
            "xmin": bounding_box["x"],
            "ymin": bounding_box["y"],
            "xmax": bounding_box["x"] + bounding_box["width"],
            "ymax": bounding_box["y"] + bounding_box["height"],
        },
        landmarks=points,
        confidence=confidence or 0.0,
    )
