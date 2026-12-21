import numpy as np
from sqlalchemy import (
    ColumnElement,
    Float,
    Text,
    and_,
    asc,
    cast,
    delete,
    desc,
    distinct,
    exists,
    func,
    literal,
    or_,
    select,
    tablesample,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, array, insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from cipher.datastores.base.image import ImageRepository
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.scope import current_scope
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.image import IMAGE_EMBEDDING_DIMENSION, ImageTable
from cipher.datastores.postgres.utils import affected_rows, engine_of
from cipher.datastores.postgres.vectors import nearest
from cipher.datastores.vector_search import IMAGE_OVERSAMPLE, WINDOW
from cipher.schemas._base.common import ModelTagType, SortOrder, UriResponse
from cipher.schemas.content.image import (
    BaseImageSearchParameters,
    Image,
    ImageCreate,
    ImagePublic,
    ImageSimilarityResult,
    ImageSimilaritySearchRequest,
    ImageSortField,
    ImageTagResult,
    ImageUpdate,
    PaginatedImageSimilarityResponse,
    PaginatedImagesResponse,
)
from cipher.schemas.content.results import CaptureMonths, MonthCount
from cipher.schemas.content.search import FoundIn
from cipher.schemas.ingestion.file import File
from cipher.schemas.interaction.tag import BLANK_TAG, TagSource, TagTargetType


def _upsert_set(excluded) -> dict:
    return {
        "embedding": excluded.embedding,
        "embedding_model": excluded.embedding_model,
        "width": excluded.width,
        "height": excluded.height,
        "camera_make": excluded.camera_make,
        "camera_model": excluded.camera_model,
        "focal_length": excluded.focal_length,
        "aperture": excluded.aperture,
        "iso": excluded.iso,
        "date_taken": excluded.date_taken,
        "gps_latitude": excluded.gps_latitude,
        "gps_longitude": excluded.gps_longitude,
        "gps_altitude": excluded.gps_altitude,
        "dataset_ids": excluded.dataset_ids,
    }


def _tag_score(tag: str):
    """`tag_scores[tag]` as a float (NULL when the tag was never scored)."""
    return ImageTable.tag_scores[tag].astext.cast(Float)


def _predicted_expr(tags: list[str], *, min_tag_score: float, is_positive: bool):
    """Build an "image is unlabelled for, and scored at least (or below) `min_tag_score` on, any of `tags`" filter.

    Reads the image's own `tag_scores` / `tags` / `negative_tags` copies -- never the `tag` table, whose
    subqueries Postgres can't flatten inside an OR (a per-image re-scan, ~27 s on 1.6k images).
    """
    return or_(
        *(
            and_(
                (_tag_score(tag) >= min_tag_score) if is_positive else (_tag_score(tag) < min_tag_score),
                ~ImageTable.tags.has_key(tag),
                ~ImageTable.negative_tags.has_key(tag),
            )
            for tag in tags
        )
    )


def _tag_filters(request: BaseImageSearchParameters) -> list:
    """Is / is not any of the filtered tags, by an analyst's label, an unlabelled model score, or either."""
    filters = []
    for tags, labels, is_positive in (
        (request.tags, ImageTable.tags, True),
        (request.negative_tags, ImageTable.negative_tags, False),
    ):
        if not tags:
            continue
        labelled = labels.has_any(array(tags))
        if request.is_verified:
            filters.append(labelled)
            continue
        predicted = _predicted_expr(tags, min_tag_score=request.min_tag_score, is_positive=is_positive)
        filters.append(predicted if request.is_verified is False else or_(labelled, predicted))
    return filters


def _scope_filters(
    datasets: list[str] | None, filetypes: list[str] | None, *, found_in: list[FoundIn] | None = None
) -> list:
    """An image in any of `datasets` (on the row), held by one file of `filetypes` found any `found_in` way.

    These are file attributes, so they match through an EXISTS against `file` rather than a join that would
    fan a row out per file sharing the image's sha256.
    """
    filters = []
    if datasets:
        filters.append(ImageTable.dataset_ids.overlap(cast(datasets, ARRAY(Text))))
    conditions = []
    if filetypes:
        conditions.append(FileTable.filetype.in_(filetypes))
    if found_in and set(found_in) != set(FoundIn):
        conditions.append(or_(*(_found_in_condition(way) for way in found_in)))
    if conditions:
        if datasets:
            conditions.append(FileTable.dataset_id.in_(datasets))
        held = select(literal(1)).select_from(FileTable).where(FileTable.sha256 == ImageTable.id, *conditions)
        filters.append(exists(held))
    return filters


def _found_in_condition(way: FoundIn) -> ColumnElement[bool]:
    """A file found this way (as `FoundIn` reads in text search)."""
    if way == FoundIn.TOP_LEVEL:
        return FileTable.parent_id.is_(None)
    if way == FoundIn.EMAIL_ATTACHMENT:
        return FileTable.is_attachment.is_(True)
    parent = aliased(FileTable)
    groups = {
        FoundIn.ARCHIVE_MEMBER: ["archive"],
        FoundIn.EMAIL_INLINE: ["email"],
        FoundIn.IN_DOCUMENT: ["document", "table"],
    }[way]
    held_by = exists(select(literal(1)).where(parent.id == FileTable.parent_id, parent.filetype_group.in_(groups)))
    return held_by if way == FoundIn.ARCHIVE_MEMBER else and_(FileTable.is_attachment.is_(False), held_by)


async def datasets_by_sha256(session: AsyncSession, sha256s: list[str]) -> dict[str, list[str]]:
    """The datasets holding a file with each of these bytes, sorted (an image row's `dataset_ids`)."""
    if not sha256s:
        return {}
    rows = await session.execute(
        select(FileTable.sha256, func.array_agg(distinct(FileTable.dataset_id)))
        .where(FileTable.sha256.in_(sha256s))
        .group_by(FileTable.sha256)
    )
    return {sha256: sorted(ids) for sha256, ids in rows.tuples().all()}


def _search_filters(request: BaseImageSearchParameters) -> list:
    """Filters shared by the browse and similarity searches."""
    filters = _scope_filters(request.datasets, request.filetypes, found_in=request.found_in)
    if request.date_from:
        filters.append(ImageTable.date_taken >= request.date_from)
    if request.date_to:
        filters.append(ImageTable.date_taken <= request.date_to)
    if request.hides_blank:
        filters.append(~ImageTable.tags.has_key(BLANK_TAG))
    filters += _tag_filters(request)
    return filters


class PostgresImageRepository(ImageRepository):
    """Postgres datastore implementation using SQLAlchemy.

    Image content is keyed by sha256 (`ImageTable.id`) and stored once no matter how many
    files share it -- the link to `file` is always `FileTable.sha256 == ImageTable.id`,
    not a stored foreign key. Search/list methods return one row per distinct image; the
    set of files an image belongs to is a separate lookup (`get_files_for_image`).
    """

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_table(self):
        """Create the image table using SQLAlchemy metadata."""
        async with engine_of(self.session).begin() as conn:
            await conn.run_sync(ImageTable.metadata.create_all)
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))

    async def get_count(self) -> int:
        """Get total count of images."""
        result = await self.session.execute(select(func.count(ImageTable.id)))
        return result.scalar_one()

    async def get_filetypes(self, datasets: list[str] | None = None) -> list[str]:
        """Get the distinct set of file types actually present among images.

        Args:
            datasets: Only count images from these datasets; None means every dataset.
        """
        stmt = select(FileTable.filetype).join(ImageTable, ImageTable.id == FileTable.sha256)
        if datasets:
            stmt = stmt.where(FileTable.dataset_id.in_(datasets))
        result = await self.session.execute(stmt.group_by(FileTable.filetype).order_by(FileTable.filetype.collate("C")))
        return list(result.scalars().all())

    async def get_tags(self, datasets: list[str] | None = None) -> list[str]:
        """The tags images carry -- labelled either way or scored by a model -- in `datasets` (None: all), by name."""
        scope = "AND i.dataset_ids && cast(:datasets AS text[])"
        result = await self.session.execute(
            text(
                "SELECT t.tag FROM image i, LATERAL ("
                "SELECT jsonb_array_elements_text(i.tags) UNION SELECT jsonb_array_elements_text(i.negative_tags) "
                "UNION SELECT jsonb_object_keys(i.tag_scores)) AS t(tag) "
                f'WHERE true {scope if datasets else ""} GROUP BY t.tag ORDER BY t.tag COLLATE "C"'
            ),
            {"datasets": datasets} if datasets else {},
        )
        return list(result.scalars().all())

    async def delete_image(self, image_id: str) -> bool:
        """Delete image content by ID (sha256) -- removes it for every file that shares it.

        A restricted caller deletes it only when every dataset holding it is one they are a member of.
        """
        where = [ImageTable.id == image_id]
        if (scope := current_scope()) is not None:
            where.append(ImageTable.dataset_ids.contained_by(sorted(scope.writable)))
        result = await self.session.execute(delete(ImageTable).where(*where))
        await self.session.commit()
        return affected_rows(result) > 0

    async def add_image(self, image: ImageCreate, file_id: str) -> Image:
        """Add image content for `file_id`.

        Returns the existing row if this sha256 (`image.id`) is already stored --
        `file_id` is only used to shape the response, not stored.
        """
        datasets = await datasets_by_sha256(self.session, [image.id])
        stmt = (
            pg_insert(ImageTable)
            .values(**image.model_dump(), dataset_ids=datasets.get(image.id, []))
            .on_conflict_do_nothing(index_elements=["id"])
            .returning(ImageTable)
        )
        result = await self.session.execute(stmt)
        image_table = result.scalar_one_or_none()
        await self.session.commit()

        if image_table is not None:
            return Image.model_validate({**image_table.__dict__, "file_id": file_id})

        existing = await self.get_image_by_id(image.id)
        assert existing is not None, f"Image insert conflicted but no row found for id={image.id}"
        return existing

    async def get_image_by_id(self, image_id: str) -> Image | None:
        """Retrieve image content by ID (sha256), with a representative file_id attached."""
        result = await self.session.execute(
            select(ImageTable, FileTable.id)
            .join(FileTable, FileTable.sha256 == ImageTable.id)
            .where(ImageTable.id == image_id)
            .order_by(FileTable.id)
            .limit(1)
        )
        row = result.one_or_none()
        if row is None:
            return None
        image_table, file_id = row
        return Image.model_validate({**image_table.__dict__, "file_id": file_id})

    async def update_image(self, image_id: str, data: ImageUpdate, *, user_id: str) -> Image | None:
        """Partially update image content -- applies to every file that shares it.

        A `tags` list sets the positive labels as `user_id` (recording only what changed).
        """
        result = await self.session.execute(select(ImageTable).where(ImageTable.id == image_id))
        image_table = result.scalar_one_or_none()
        if image_table is None:
            return None

        for field, value in data.model_dump(exclude_unset=True, exclude={"tags"}).items():
            setattr(image_table, field, value)
        await self.session.commit()
        if data.tags is not None:
            await PostgresTagRepository(self.session).set_tags(
                target_type=TagTargetType.CONTENT,
                target_id=image_id,
                tags=data.tags,
                source=TagSource.user(user_id),
            )
        return await self.get_image_by_id(image_id)

    async def tag_images(
        self, *, image_ids: list[str], tag: str, tag_type: ModelTagType | None, user_id: str
    ) -> ImageTagResult:
        """Label images with `tag` as `user_id`: positive or negative (the latest label wins), None clears it."""
        existing = await self.session.execute(select(ImageTable.id).where(ImageTable.id.in_(image_ids)))
        found = list(existing.scalars().all())
        await PostgresTagRepository(self.session).label(
            target_type=TagTargetType.CONTENT,
            target_ids=found,
            tag=tag,
            label=tag_type,
            source=TagSource.user(user_id),
        )
        return ImageTagResult(updated=len(found))

    async def annotate_images(
        self, *, tag: str, positive: list[str], negative: list[str], cleared: list[str], user_id: str
    ) -> ImageTagResult:
        """Save one tag's labels for a batch of images as `user_id` in a single transaction."""
        tag_repo = PostgresTagRepository(self.session)
        for label, image_ids in ((ModelTagType.POSITIVE, positive), (ModelTagType.NEGATIVE, negative), (None, cleared)):
            await tag_repo.label(
                target_type=TagTargetType.CONTENT,
                target_ids=image_ids,
                tag=tag,
                label=label,
                source=TagSource.user(user_id),
                commit=False,
            )
        await self.session.commit()
        return ImageTagResult(updated=len({*positive, *negative, *cleared}))

    async def set_tag_scores(self, *, tag: str, scores: dict[str, float], model: str) -> None:
        """Record `model`'s confidence that `tag` applies, keyed by image id (sha256)."""
        await PostgresTagRepository(self.session).score(
            target_type=TagTargetType.CONTENT, tag=tag, scores=scores, model=model
        )

    async def get_image_uri(self, image_id: str) -> UriResponse | None:
        """Retrieve a URI to download this image's content from (any file with it will do)."""
        result = await self.session.execute(
            select(FileTable.uri, FileTable.mime_type)
            .join(ImageTable, ImageTable.id == FileTable.sha256)
            .where(ImageTable.id == image_id)
            .order_by(FileTable.id)
            .limit(1)
        )
        row = result.one_or_none()

        if row:
            uri, mime_type = row
            return UriResponse(uri=uri, mime_type=mime_type)
        return None

    async def get_image_by_file_id(self, file_id: str) -> Image | None:
        """Retrieve image content for a given file (resolved via the file's sha256)."""
        result = await self.session.execute(
            select(ImageTable).join(FileTable, FileTable.sha256 == ImageTable.id).where(FileTable.id == file_id)
        )
        image_table = result.scalar_one_or_none()
        if image_table is None:
            return None
        return Image.model_validate({**image_table.__dict__, "file_id": file_id})

    async def capture_months(self, *, datasets: list[str] | None) -> CaptureMonths:
        """Distinct images per month they were taken (EXIF), oldest first, and how many have no capture date."""
        month = func.to_char(ImageTable.date_taken, "YYYY-MM")
        scoped = _scope_filters(datasets, None)
        rows = await self.session.execute(
            select(month, func.count())
            .where(*scoped, ImageTable.date_taken.is_not(None))
            .group_by(month)
            .order_by(month)
        )
        undated = await self.session.execute(
            select(func.count()).select_from(ImageTable).where(*scoped, ImageTable.date_taken.is_(None))
        )
        return CaptureMonths(
            months=[MonthCount(month=m, files=n) for m, n in rows.tuples()], undated=undated.scalar_one()
        )

    async def get_files_for_image(self, image_id: str) -> list[File]:
        """List every file whose content is this image (matched on sha256)."""
        result = await self.session.execute(
            select(FileTable).where(FileTable.sha256 == image_id).order_by(FileTable.id)
        )
        return [File.model_validate(f) for f in result.scalars().all()]

    async def upsert_image(self, image: ImageCreate, file_id: str) -> Image:
        """Upsert image content -- insert or update if this sha256 already exists.

        `file_id` is only used to shape the response, not stored.
        """
        datasets = await datasets_by_sha256(self.session, [image.id])
        stmt = pg_insert(ImageTable).values(**image.model_dump(), dataset_ids=datasets.get(image.id, []))
        upsert_stmt = stmt.on_conflict_do_update(index_elements=["id"], set_=_upsert_set(stmt.excluded)).returning(
            ImageTable
        )

        result = await self.session.execute(upsert_stmt)
        await self.session.commit()

        image_table = result.scalar_one()
        return Image.model_validate({**image_table.__dict__, "file_id": file_id})

    async def upsert_image_batch(self, images: list[ImageCreate]) -> None:
        """Upsert a batch of image content rows, each with the datasets holding its bytes."""
        if not images:
            return

        datasets = await datasets_by_sha256(self.session, [img.id for img in images])
        rows = [{**img.model_dump(), "dataset_ids": datasets.get(img.id, [])} for img in images]

        stmt = pg_insert(ImageTable).values(rows)
        upsert_stmt = stmt.on_conflict_do_update(index_elements=["id"], set_=_upsert_set(stmt.excluded))

        await self.session.execute(upsert_stmt)
        await self.session.commit()

        del rows

    async def get_embedding_by_image_id(self, image_id: str) -> list[float] | None:
        """Retrieve embedding vector for a given image ID."""
        result = await self.session.execute(select(ImageTable.embedding).where(ImageTable.id == image_id))
        embedding = result.scalar_one_or_none()

        if embedding is None:
            return None

        if isinstance(embedding, np.ndarray):
            return embedding.tolist()
        return embedding

    async def get_embeddings(self, image_ids: list[str]) -> dict[str, list[float]]:
        """`{image_id: embedding}` for the given ids that have been embedded."""
        if not image_ids:
            return {}
        result = await self.session.execute(
            select(ImageTable.id, ImageTable.embedding).where(
                ImageTable.id.in_(image_ids), ImageTable.embedding.is_not(None)
            )
        )
        return {image_id: np.asarray(embedding).tolist() for image_id, embedding in result.all()}

    async def labelled_embeddings(
        self, *, tags: list[str] | None, embedding_model: str
    ) -> dict[str, tuple[np.ndarray, np.ndarray]]:
        """Per tag: (positive, hard-negative) embeddings of images labelled with it, from one embedding model.

        `tags=None` means every tag with at least one label. GIN-indexed on `tags` / `negative_tags`.
        """
        label_filter = (
            or_(ImageTable.tags.has_any(array(tags)), ImageTable.negative_tags.has_any(array(tags)))
            if tags
            else or_(
                func.jsonb_array_length(ImageTable.tags) > 0, func.jsonb_array_length(ImageTable.negative_tags) > 0
            )
        )
        rows = await self.session.execute(
            select(ImageTable.tags, ImageTable.negative_tags, ImageTable.embedding).where(
                label_filter, ImageTable.embedding.is_not(None), ImageTable.embedding_model == embedding_model
            )
        )
        positives: dict[str, list] = {}
        negatives: dict[str, list] = {}
        for row_tags, row_negative_tags, embedding in rows.all():
            for tag in row_tags:
                positives.setdefault(tag, []).append(embedding)
            for tag in row_negative_tags:
                negatives.setdefault(tag, []).append(embedding)
        wanted = tags or sorted(positives.keys() | negatives.keys())
        dim = IMAGE_EMBEDDING_DIMENSION
        return {
            tag: (
                np.asarray(positives.get(tag, []), dtype=np.float32).reshape(-1, dim),
                np.asarray(negatives.get(tag, []), dtype=np.float32).reshape(-1, dim),
            )
            for tag in wanted
        }

    async def sample_unlabeled_embeddings(self, *, tags: list[str], embedding_model: str, limit: int) -> np.ndarray:
        """Up to `limit` random embeddings of images labelled with none of `tags` (weak negatives).

        Uses `TABLESAMPLE` sized from the table's row count, so it reads a fraction of the table, not all of it.
        """
        if limit <= 0:
            return np.empty((0, IMAGE_EMBEDDING_DIMENSION), dtype=np.float32)
        total = await self.session.scalar(select(func.count()).select_from(ImageTable)) or 1
        percent = min(100.0, 300.0 * limit / total)
        sampled = aliased(ImageTable, tablesample(ImageTable, func.bernoulli(percent)))
        rows = await self.session.execute(
            select(sampled.embedding)
            .where(
                sampled.embedding.is_not(None),
                sampled.embedding_model == embedding_model,
                ~sampled.tags.has_any(array(tags)),
                ~sampled.negative_tags.has_any(array(tags)),
            )
            .limit(limit)
        )
        return np.asarray([e for (e,) in rows.all()], dtype=np.float32).reshape(-1, IMAGE_EMBEDDING_DIMENSION)

    async def embedding_batches(self, *, embedding_model: str, dataset_id: str | None = None, batch_size: int = 4096):
        """Yield `(image_ids, [N, D] embeddings)` batches in id order (keyset paging, no OFFSET)."""
        after = ""
        while True:
            stmt = (
                select(ImageTable.id, ImageTable.embedding)
                .where(
                    ImageTable.id > after,
                    ImageTable.embedding.is_not(None),
                    ImageTable.embedding_model == embedding_model,
                )
                .order_by(ImageTable.id)
                .limit(batch_size)
            )
            if dataset_id:
                stmt = stmt.where(*_scope_filters([dataset_id], None))
            rows = (await self.session.execute(stmt)).all()
            if not rows:
                return
            yield [r[0] for r in rows], np.asarray([r[1] for r in rows], dtype=np.float32)
            after = rows[-1][0]

    async def search_images(self, request: BaseImageSearchParameters) -> PaginatedImagesResponse:
        """Retrieve images with general filtering and sorting, one row per distinct image.

        Results are keyed by sha256 (`ImageTable.id`) only -- content is
        deduplicated across files. `datasets`/`filetypes` are file attributes, so
        they filter on the row's `dataset_ids` (filetypes via an EXISTS against `file`,
        see `_scope_filters`) rather than a join that would fan a row out per file. The files an image belongs
        to are fetched separately via `get_files_for_image`.
        """
        filters = _search_filters(request)

        count_query = select(func.count()).select_from(ImageTable).where(*filters)
        total_count = (await self.session.execute(count_query)).scalar_one()

        # `tag_score` ranks by the first filtered tag's score, so predictions are reviewed in confidence order.
        is_score_sort = request.sort_by == ImageSortField.TAG_SCORE and request.tags and not request.is_verified
        sort_column = _tag_score(request.tags[0]) if is_score_sort else ImageTable.date_taken
        direction = sort_column.desc() if request.sort_order == SortOrder.DESC else sort_column.asc()
        # ImageTable.id is unique -- append it so offset pagination is
        # deterministic even when the sort key is null or shared.
        paginated_query = (
            select(ImageTable)
            .where(*filters)
            .order_by(direction.nulls_last(), ImageTable.id)
            .offset((request.page - 1) * request.limit)
            .limit(request.limit)
        )

        result = await self.session.execute(paginated_query)
        images = [ImagePublic.model_validate(img.__dict__) for img in result.scalars().all()]

        return PaginatedImagesResponse(
            total=total_count,
            page=request.page,
            limit=request.limit,
            data=images,
        )

    async def search_similar_images(self, request: ImageSimilaritySearchRequest) -> PaginatedImageSimilarityResponse:
        """Retrieve images by knn similarity search using inner product, one row per distinct image.

        `max_inner_product` (pgvector's `<#>`) is a *distance*: it returns the
        negative inner product, so smaller means more similar. Similarity
        sort therefore always orders ascending on it regardless of
        `sort_order` -- that toggle only applies to the date-sort branch --
        mirroring `PostgresFaceRepository.search_similar_faces`.

        Results are keyed by sha256 (`ImageTable.id`) only -- the embedding lives
        on the image, so file occurrences are irrelevant to ranking. File-level
        filters are on-row `dataset_ids` (filetypes via an EXISTS against `file`), which
        also keeps pgvector's index usable. The search ranks the `WINDOW` (`vector_search.py`) nearest
        images (binary-quantized shortlist, re-ranked exactly; `postgres/vectors.py`), then applies
        `min_similarity` and the sort; the total counts matches within that window.
        """
        distance_expr = ImageTable.embedding.max_inner_product(request.embedding)
        # Without this, HNSW stops after `ef_search` candidates and a selective
        # dataset/tag filter silently returns fewer rows than exist.
        await self.session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        window = nearest(
            id_column=ImageTable.id,
            embedding=ImageTable.embedding,
            distance=distance_expr,
            query=request.embedding,
            dims=IMAGE_EMBEDDING_DIMENSION,
            where=_search_filters(request),
            limit=max(WINDOW, request.page * request.limit),
            oversample=IMAGE_OVERSAMPLE,
        )
        filters = [ImageTable.id.in_(window)]
        if request.min_similarity is not None:
            filters.append(distance_expr <= -request.min_similarity)

        count_query = select(func.count()).select_from(ImageTable).where(*filters)
        total_count = (await self.session.execute(count_query)).scalar_one()

        base_query = select(ImageTable, (-distance_expr).label("similarity_score")).where(*filters)
        if request.sort_by == ImageSortField.SIMILARITY:
            primary_sort = asc(distance_expr)
        else:
            sort_col = ImageTable.date_taken
            primary_sort = (desc(sort_col) if request.sort_order == SortOrder.DESC else asc(sort_col)).nulls_last()
        # ImageTable.id is unique -- append it so offset pagination is
        # deterministic when the primary sort key has ties.
        paginated_query = (
            base_query.order_by(primary_sort, ImageTable.id)
            .offset((request.page - 1) * request.limit)
            .limit(request.limit)
        )

        result = await self.session.execute(paginated_query)
        rows = list(result.all())

        images = [
            ImageSimilarityResult.model_validate(
                {
                    **ImagePublic.model_validate(image.__dict__).model_dump(),
                    "similarity_score": max(0.0, min(1.0, similarity_score)),
                }
            )
            for image, similarity_score in rows
        ]

        return PaginatedImageSimilarityResponse(
            total=total_count,
            page=request.page,
            limit=request.limit,
            data=images,
        )
