from collections.abc import Collection
from datetime import UTC, datetime

from loguru import logger
from sqlalchemy import ColumnElement, any_, asc, delete, desc, exists, func, literal, or_, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.dataset import DatasetRepository
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.enrichment_run import EnrichmentRunTable
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.event import EventTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.image import ImageTable
from cipher.datastores.postgres.tables.tag import TagTable
from cipher.datastores.postgres.tables.user import UserDatasetAccessTable, UserTable
from cipher.datastores.postgres.utils import affected_rows, any_of, contains_pattern, engine_of
from cipher.schemas.ingestion.dataset import (
    Dataset,
    DatasetCreate,
    DatasetSortField,
    DatasetsRequest,
    DatasetStagingSummary,
    DatasetStatsRequest,
    DatasetStatsResponse,
    DatasetSummary,
    DatasetUpdate,
    FiletypeBreakdownItem,
    FiletypeGroupInventory,
    LoadHistogramBucket,
    PaginatedDatasetsResponse,
    SortOrder,
)
from cipher.schemas.ingestion.start import COMPUTER_CHECK_NOTE
from cipher.schemas.interaction.tag import TagTargetType

# `grouping(filetype, filetype_group, bucket)` of each grouping set in `get_dataset_stats`: a bit per column left out
_BY_FILETYPE, _BY_GROUP, _BY_BUCKET, _TOTAL = 0b001, 0b101, 0b110, 0b111


def _most_first(items: list[FiletypeBreakdownItem]) -> list[FiletypeBreakdownItem]:
    """Most files first, then by name (byte order, unnamed last), as `ORDER BY count DESC, name COLLATE "C"`."""
    return sorted(items, key=lambda item: (-item.count, item.filetype is None, item.filetype or ""))


class PostgresDatasetRepository(DatasetRepository):
    """Postgres datastore implementation using SQLAlchemy."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_table(self):
        """Create the dataset table using SQLAlchemy metadata."""
        async with engine_of(self.session).begin() as conn:
            await conn.run_sync(DatasetTable.metadata.create_all)

    async def delete_table(self):
        """Drop the dataset table using SQLAlchemy metadata."""
        async with engine_of(self.session).begin() as conn:
            await conn.run_sync(DatasetTable.metadata.drop_all)

    async def get_count(self) -> int:
        """Get total count of datasets."""
        result = await self.session.execute(select(func.count(DatasetTable.id)))
        return result.scalar_one()

    async def delete_dataset(self, dataset_id: str) -> bool:
        """Delete a dataset by ID (and from every user's selection). Returns True if deleted, False if not found.

        Images (and their faces) are keyed by content, not dataset: the ones no other dataset's file still has
        are deleted with it. So are the tags on its content, entities and events that no longer exist anywhere
        (content another dataset still holds keeps its tags).
        """
        sha256s = select(FileTable.sha256).where(FileTable.dataset_id == dataset_id).distinct()
        image_ids = list((await self.session.execute(sha256s)).scalars())
        tag_targets = {
            TagTargetType.CONTENT: image_ids,
            TagTargetType.ENTITY: list(
                (
                    await self.session.execute(
                        select(EntityTable.id).where(EntityTable.dataset_ids.contains([dataset_id]))
                    )
                ).scalars()
            ),
            TagTargetType.EVENT: list(
                (
                    await self.session.execute(
                        select(EventTable.id).where(EventTable.dataset_ids.contains([dataset_id]))
                    )
                ).scalars()
            ),
        }
        await self.session.execute(
            update(UserTable)
            .where(literal(dataset_id) == any_(UserTable.selected_dataset_ids))
            .values(selected_dataset_ids=func.array_remove(UserTable.selected_dataset_ids, dataset_id))
        )
        result = await self.session.execute(delete(DatasetTable).where(DatasetTable.id == dataset_id))
        if image_ids:
            still_held = select(FileTable.sha256).where(FileTable.sha256 == ImageTable.id).exists()
            images = await self.session.execute(delete(ImageTable).where(any_of(ImageTable.id, image_ids), ~still_held))
            logger.info(f"Deleted {affected_rows(images)} images no other dataset holds")
        await self._delete_orphan_tags(tag_targets)
        return affected_rows(result) > 0

    async def _delete_orphan_tags(self, targets: dict[TagTargetType, list[str]]) -> None:
        """Delete the tags on these targets that no longer exist (content no file holds, deleted entities/events)."""
        still_there = {
            TagTargetType.CONTENT: select(FileTable.sha256).where(FileTable.sha256 == TagTable.target_id).exists(),
            TagTargetType.ENTITY: select(EntityTable.id).where(EntityTable.id == TagTable.target_id).exists(),
            TagTargetType.EVENT: select(EventTable.id).where(EventTable.id == TagTable.target_id).exists(),
        }
        for target_type, target_ids in targets.items():
            if not target_ids:
                continue
            tags = await self.session.execute(
                delete(TagTable).where(
                    TagTable.target_type == target_type,
                    any_of(TagTable.target_id, target_ids),
                    ~still_there[target_type],
                )
            )
            if count := affected_rows(tags):
                logger.info(f"Deleted {count} tags on {target_type.value} no other dataset holds")

    async def add_dataset(self, dataset: DatasetCreate) -> Dataset:
        """Add a new dataset if it doesn't exist, otherwise return the existing dataset."""
        # Check if dataset with this name already exists
        result = await self.session.execute(select(DatasetTable).where(DatasetTable.name == dataset.name))
        existing = result.scalar_one_or_none()

        if existing:
            return Dataset.model_validate(existing)

        data = dataset.model_dump()
        dataset_table = DatasetTable(**data)

        self.session.add(dataset_table)
        await self.session.flush()
        await self.session.refresh(dataset_table)

        return Dataset.model_validate(dataset_table)

    async def add_datasets(self, datasets: list[DatasetCreate], refresh: bool = False) -> list[Dataset]:
        """Bulk add datasets to the database."""
        # Convert to table models
        dataset_tables = [DatasetTable(**ds.model_dump()) for ds in datasets]

        self.session.add_all(dataset_tables)
        await self.session.flush()

        if refresh:
            dataset_ids = [ds.id for ds in dataset_tables]
            result = await self.session.execute(select(DatasetTable).where(DatasetTable.id.in_(dataset_ids)))
            dataset_tables = list(result.scalars().all())

        return [Dataset.model_validate(ds) for ds in dataset_tables]

    async def get_dataset_by_id(self, dataset_id: str) -> Dataset | None:
        """Retrieve dataset by ID."""
        result = await self.session.execute(select(DatasetTable).where(DatasetTable.id == dataset_id))
        dataset_table = result.scalar_one_or_none()

        return Dataset.model_validate(dataset_table) if dataset_table else None

    async def get_datasets(
        self, request: DatasetsRequest | dict | None = None, *, accessible_ids: Collection[str] | None = None
    ) -> PaginatedDatasetsResponse:
        """Query datasets with filtering, pagination, and sorting.

        Each row is enriched with file_count/total_size_bytes/filetype_count
        aggregated from `file`, via a LEFT JOIN so empty datasets still
        appear (with zero stats) rather than being dropped by an inner join.
        `accessible_ids` (None = everything, e.g. an admin) are the caller's datasets: the listing
        is those plus any discoverable ones, each flagged with `has_access`. The sample files of a
        system check are left out: they are deleted as soon as it ends.
        """
        if isinstance(request, dict):
            request = DatasetsRequest(**request)
        elif request is None:
            request = DatasetsRequest()

        file_stats = (
            select(
                FileTable.dataset_id.label("dataset_id"),
                func.count(FileTable.id).label("file_count"),
                func.coalesce(func.sum(FileTable.size), 0).label("total_size_bytes"),
                func.count(func.distinct(FileTable.filetype)).label("filetype_count"),
            )
            .group_by(FileTable.dataset_id)
            .subquery()
        )
        member_count_expr = (
            select(func.count())
            .where(UserDatasetAccessTable.dataset_id == DatasetTable.id)
            .correlate(DatasetTable)
            .scalar_subquery()
        )
        file_count_expr = func.coalesce(file_stats.c.file_count, 0)
        total_size_expr = func.coalesce(file_stats.c.total_size_bytes, 0)
        filetype_count_expr = func.coalesce(file_stats.c.filetype_count, 0)

        is_system_check = exists().where(
            EnrichmentRunTable.dataset_id == DatasetTable.id, EnrichmentRunTable.note == COMPUTER_CHECK_NOTE
        )
        where_clause: list[ColumnElement[bool]] = [~is_system_check]
        if request.kind:
            where_clause.append(DatasetTable.kind == request.kind)
        has_access_expr = literal(True)
        if accessible_ids is not None:
            has_access_expr = DatasetTable.id.in_(list(accessible_ids))
            where_clause.append(or_(has_access_expr, DatasetTable.is_discoverable.is_(True)))
        if request.query:
            where_clause.append(
                or_(
                    DatasetTable.name.ilike(contains_pattern(request.query)),
                    DatasetTable.description.ilike(contains_pattern(request.query)),
                )
            )
        if request.date_created_from:
            where_clause.append(DatasetTable.date_created >= request.date_created_from)
        if request.date_created_to:
            where_clause.append(DatasetTable.date_created <= request.date_created_to)
        if request.date_last_updated_from:
            where_clause.append(DatasetTable.date_last_updated >= request.date_last_updated_from)
        if request.date_last_updated_to:
            where_clause.append(DatasetTable.date_last_updated <= request.date_last_updated_to)

        count_result = await self.session.execute(select(func.count(DatasetTable.id)).where(*where_clause))
        total_count = count_result.scalar_one()

        data_stmt = select(
            DatasetTable, file_count_expr, total_size_expr, filetype_count_expr, member_count_expr, has_access_expr
        ).outerjoin(file_stats, DatasetTable.id == file_stats.c.dataset_id)
        data_stmt = data_stmt.where(*where_clause)

        sort_column = {
            DatasetSortField.NAME: DatasetTable.name.collate("C"),
            DatasetSortField.DATE_CREATED: DatasetTable.date_created,
            DatasetSortField.DATE_LAST_UPDATED: DatasetTable.date_last_updated,
            DatasetSortField.FILE_COUNT: file_count_expr,
            DatasetSortField.TOTAL_SIZE_BYTES: total_size_expr,
            DatasetSortField.FILETYPE_COUNT: filetype_count_expr,
        }[DatasetSortField(request.sort_by)]
        data_stmt = data_stmt.order_by(
            desc(sort_column) if request.sort_order == SortOrder.DESC else asc(sort_column), DatasetTable.id
        )

        data_stmt = data_stmt.offset((request.page - 1) * request.limit).limit(request.limit)

        data_result = await self.session.execute(data_stmt)
        datasets = [
            DatasetSummary.model_validate(
                {
                    **Dataset.model_validate(dataset_table).model_dump(),
                    "file_count": file_count,
                    "total_size_bytes": total_size_bytes,
                    "filetype_count": filetype_count,
                    "member_count": member_count,
                    "has_access": has_access,
                }
            )
            for dataset_table, file_count, total_size_bytes, filetype_count, member_count, has_access in data_result.all()
        ]

        return PaginatedDatasetsResponse(total=total_count, page=request.page, limit=request.limit, data=datasets)

    async def get_dataset_stats(self, dataset_id: str, request: DatasetStatsRequest) -> DatasetStatsResponse:
        """Aggregate a dataset's files by filetype, group, and load time bucket.

        All three breakdowns are scoped to the same requested date range.
        """
        where_clause = [FileTable.dataset_id == dataset_id]
        if request.date_from:
            where_clause.append(FileTable.date_loaded >= request.date_from)
        if request.date_to:
            where_clause.append(FileTable.date_loaded <= request.date_to)
        if request.filetype:
            where_clause.append(FileTable.filetype == request.filetype)
        if request.filetype_group:
            where_clause.append(FileTable.filetype_group == request.filetype_group)

        # one pass over the files for all four breakdowns (each its own scan took ~0.3 s on Enron)
        bucket = func.date_trunc(request.granularity, FileTable.date_loaded)
        rows = await self.session.execute(
            select(
                func.grouping(FileTable.filetype, FileTable.filetype_group, bucket),
                FileTable.filetype,
                FileTable.filetype_group,
                bucket,
                func.count(),
                func.coalesce(func.sum(FileTable.size), 0),
            )
            .where(*where_clause)
            .group_by(
                func.grouping_sets(
                    tuple_(FileTable.filetype, FileTable.filetype_group),
                    tuple_(FileTable.filetype_group),
                    tuple_(bucket),
                    tuple_(),
                )
            )
        )
        by_set: dict[int, list] = {_BY_FILETYPE: [], _BY_GROUP: [], _BY_BUCKET: [], _TOTAL: []}
        for grouping, *row in rows.all():
            by_set[grouping].append(row)
        _, _, _, total_files, total_size_bytes = by_set[_TOTAL][0] if by_set[_TOTAL] else (None, None, None, 0, 0)
        by_filetype = _most_first(
            [
                FiletypeBreakdownItem(filetype=row[0], filetype_group=row[1], count=row[3])
                for row in by_set[_BY_FILETYPE]
            ]
        )
        by_filetype_group = _most_first(
            [FiletypeBreakdownItem(filetype=row[1], count=row[3]) for row in by_set[_BY_GROUP]]
        )
        loaded_over_time = [
            LoadHistogramBucket(date_bucket=row[2], count=row[3])
            for row in sorted(by_set[_BY_BUCKET], key=lambda row: (row[2] is None, row[2] or datetime.min))
        ]

        return DatasetStatsResponse(
            total_files=total_files,
            total_size_bytes=total_size_bytes,
            by_filetype=by_filetype,
            by_filetype_group=by_filetype_group,
            loaded_over_time=loaded_over_time,
        )

    async def mark_staged(self, dataset_id: str) -> None:
        """Stamp `date_staged` the first time staging completes; a no-op after."""
        await self.session.execute(
            update(DatasetTable)
            .where(DatasetTable.id == dataset_id, DatasetTable.date_staged.is_(None))
            .values(date_staged=datetime.now(UTC))
        )

    async def get_staging_summary(self, dataset_id: str) -> DatasetStagingSummary:
        """Per-`filetype_group` counts + sizes and whether staging has completed.

        `is_staged` is true once the dataset has at least one file (staging is
        stamped on load); `date_staged` carries the actual milestone time.
        """
        dataset = (
            await self.session.execute(select(DatasetTable).where(DatasetTable.id == dataset_id))
        ).scalar_one_or_none()

        rows = (
            await self.session.execute(
                select(
                    FileTable.filetype_group,
                    func.count(FileTable.id),
                    func.coalesce(func.sum(FileTable.size), 0),
                )
                .where(FileTable.dataset_id == dataset_id)
                .group_by(FileTable.filetype_group)
                .order_by(desc(func.count(FileTable.id)), FileTable.filetype_group.collate("C"))
            )
        ).all()

        by_group = [
            FiletypeGroupInventory(filetype_group=group or "unknown", count=count, size_bytes=int(size or 0))
            for group, count, size in rows
        ]
        file_count = sum(g.count for g in by_group)
        date_staged = getattr(dataset, "date_staged", None) if dataset is not None else None

        return DatasetStagingSummary(
            dataset_id=dataset_id,
            is_staged=file_count > 0,
            date_staged=date_staged,
            file_count=file_count,
            total_size_bytes=sum(g.size_bytes for g in by_group),
            by_group=by_group,
        )

    async def update_dataset(self, dataset_id: str, data: DatasetUpdate) -> Dataset:
        """Update a dataset by ID."""
        update_dict = data.model_dump(exclude_unset=True, by_alias=False)
        logger.info(f"Updating dataset {dataset_id} with: {update_dict}")

        stmt = update(DatasetTable).where(DatasetTable.id == dataset_id).values(**update_dict).returning(DatasetTable)

        result = await self.session.execute(stmt)

        dataset_table = result.scalar_one_or_none()

        if not dataset_table:
            raise ValueError(f"Dataset not found: {dataset_id}")

        return Dataset.model_validate(dataset_table)

    async def exists(self, dataset_id: str) -> bool:
        """Check if a dataset exists."""
        result = await self.session.execute(select(func.count(DatasetTable.id)).where(DatasetTable.id == dataset_id))
        return result.scalar_one() > 0

    async def get_by_name(self, name: str) -> Dataset | None:
        """Get a dataset by name."""
        result = await self.session.execute(select(DatasetTable).where(DatasetTable.name == name))
        dataset_table = result.scalar_one_or_none()
        return Dataset.model_validate(dataset_table) if dataset_table else None
