import os
from collections.abc import Mapping
from datetime import datetime

from sqlalchemy import (
    ColumnElement,
    Float,
    Row,
    and_,
    case,
    desc,
    distinct,
    exists,
    func,
    literal,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from cipher.datastores.base.file import FileRepository, file_browser_item, folder_browser_item
from cipher.datastores.postgres.lookups import MIN_INDEXED_LENGTH, files_where
from cipher.datastores.postgres.repositories.extracted_text import content_datasets
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.search_facets import FacetKind, precounted_search_facets
from cipher.datastores.postgres.tables.chunk import ChunkTable
from cipher.datastores.postgres.tables.enrichment import EnrichmentTable
from cipher.datastores.postgres.tables.extracted_text import ExtractedTextTable
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.utils import any_of, contains_pattern
from cipher.schemas._base.common import ModelTagType
from cipher.schemas.content.search import FiletypeFacet, SourceFacets, SourceValueCount
from cipher.schemas.identity.emblem import EMBLEM_TAG
from cipher.schemas.ingestion.enrichment import (
    EnrichableType,
    EnrichmentType,
    FiletypeSelection,
    ProcessingStatus,
)
from cipher.schemas.ingestion.estimation import CandidateCounts, OcrPages, TextSize
from cipher.schemas.ingestion.file import (
    File,
    FileBrowserItem,
    FileBrowserRequest,
    FileBrowserResponse,
    FileCreate,
    FileInstanceSortField,
    FiletypeCoverage,
    FolderListing,
    FolderSummary,
    PaginatedFileResponse,
    SortOrder,
)
from cipher.schemas.interaction.tag import HAS_TEXT_TAG, IDENTITY_DOCUMENT_TAG, TagSource, TagTargetType

TEXT_SIZE_SAMPLE = 30_000
"""Texts measured per filetype to estimate how much text it holds; all of them when it has fewer."""


def _file_row(file: FileCreate) -> dict:
    """A `FileCreate` as an insert row (JSONB columns dumped JSON-safe)."""
    row = file.model_dump(exclude={"compression", "page_count"})
    row["compression"] = file.compression.model_dump(mode="json") if file.compression else None
    row["metadata_"] = None if file.page_count is None else {"page_count": file.page_count}
    return row


def _folder(path: str) -> str:
    """`path` as a `file.folder_path` value (trailing slash; `/` for the root)."""
    return "/" if path == "/" else path.rstrip("/") + "/"


# Skip scan over (dataset_id, folder_path): each step jumps past every folder below the last child
# found (`chr(1114111)` sorts after any character in C order), so a folder with a million files
# below it costs one probe per child folder.
_CHILD_FOLDERS_SQL = """
WITH RECURSIVE child(name) AS (
    SELECT split_part(substr(first, length(:prefix) + 1), '/', 1)
    FROM (
        SELECT min(folder_path) AS first FROM file
        WHERE dataset_id = :dataset_id AND folder_path > :prefix AND folder_path < :prefix || chr(1114111)
    ) s
    WHERE first IS NOT NULL
    UNION ALL
    SELECT split_part(substr(next, length(:prefix) + 1), '/', 1)
    FROM child c, LATERAL (
        SELECT min(folder_path) AS next FROM file
        WHERE dataset_id = :dataset_id
          AND folder_path > :prefix || c.name || '/' || chr(1114111)
          AND folder_path < :prefix || chr(1114111)
    ) s
    WHERE next IS NOT NULL
)
SELECT name FROM child
"""


def _by_count(name: str):  # noqa: ANN202 -- a sort key
    """Most files first, then by `name` (the order the facet queries return)."""
    return lambda facet: (-facet["file_count"], facet[name])


def _has_chunks():  # noqa: ANN202 -- SQL expression
    """Text search can reach the file: its text has chunks, or a file without text has an AI summary of its bytes."""
    on_text = select(ChunkTable.id).where(ChunkTable.text_id == FileTable.text_id).exists()
    on_bytes = select(ChunkTable.id).where(ChunkTable.sha256 == FileTable.sha256).exists()
    return or_(on_text, and_(FileTable.text_id.is_(None), on_bytes))


def _is_file_at(dataset_id: str, path):  # noqa: ANN001, ANN202 -- SQL expressions
    """A file sits at exactly `path` (so a "folder" there is really an archive holding members)."""
    archive = aliased(FileTable)
    return select(archive.id).where(archive.dataset_id == dataset_id, archive.path == path).exists()


def _named(query: str) -> ColumnElement[bool]:
    """File name contains `query`."""
    pattern = contains_pattern(query)
    condition = FileTable.filename.ilike(pattern)
    if len(query) < MIN_INDEXED_LENGTH:
        return condition
    return files_where(condition, lookup="filename_like", wanted=pattern)


def _mentions_checked(*, is_checked: bool) -> ColumnElement[bool]:
    """Files with text whose mentions an analyst marked checked (or, with False, text not yet checked)."""
    checked = ExtractedTextTable.date_mentions_checked
    return exists().where(
        ExtractedTextTable.id == FileTable.text_id, checked.is_not(None) if is_checked else checked.is_(None)
    )


class PostgresFileRepository(FileRepository):
    """Postgres datastore implementation using SQLAlchemy."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def upsert_file(self, file_data: FileCreate) -> File:
        """Upsert a file.

        Returns:
            The upserted File object.
        """
        data = _file_row(file_data)

        stmt = (
            pg_insert(FileTable)
            .values(**data)
            .on_conflict_do_nothing(index_elements=["dataset_id", "path"])
            .returning(FileTable.id)
        )

        result = await self.session.execute(stmt)
        file_id = result.scalar_one_or_none()
        if file_id:
            await content_datasets(self.session, sha256s=[data["sha256"]])

        if file_id:
            # New file was inserted
            result = await self.session.execute(select(FileTable).where(FileTable.id == file_id))
            file_orm = result.scalar_one()
            return File.model_validate(file_orm)

        # File already exists, fetch it
        result = await self.session.execute(
            select(FileTable).where(
                FileTable.dataset_id == data["dataset_id"],
                FileTable.path == data["path"],
            )
        )
        file_orm = result.scalar_one()
        return File.model_validate(file_orm)

    async def bulk_upsert_files(self, files: list[FileCreate]) -> int:
        """Insert many files in one statement; a file already staged (same `dataset_id`, `path`) is kept.

        Returns the number of files added.
        """
        if not files:
            return 0

        rows = [_file_row(f) for f in files]
        stmt = (
            pg_insert(FileTable)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["dataset_id", "path"])
            .returning(FileTable.sha256)
        )
        added = (await self.session.scalars(stmt)).all()
        # Bytes already stored (an image, its faces, an identity document) are now in this dataset too.
        await content_datasets(self.session, sha256s=sorted({sha256 for sha256 in added if sha256}))
        return len(added)

    async def get_file_by_id(self, file_id: str) -> File | None:
        """Retrieve a file by its ID."""
        result = await self.session.execute(select(FileTable).where(FileTable.id == file_id))
        file_orm = result.scalar_one_or_none()
        if file_orm is None:
            return None
        return File.model_validate(file_orm)

    async def list_children(self, *, parent_id: str, limit: int = 500, attachments_only: bool = False) -> list[File]:
        """Files found inside a file -- email attachments, archive members -- in path order."""
        conditions = [FileTable.parent_id == parent_id]
        if attachments_only:
            conditions.append(FileTable.is_attachment)
        result = await self.session.execute(
            select(FileTable).where(*conditions).order_by(FileTable.path.collate("C"), FileTable.id).limit(limit)
        )
        return [File.model_validate(orm) for orm in result.scalars().all()]

    async def sha256s_in_datasets(self, *, sha256s: list[str], dataset_ids: list[str]) -> set[str]:
        """Which of this content has a file in any of these datasets (deduplicated images can span several)."""
        result = await self.session.execute(
            select(distinct(FileTable.sha256)).where(
                FileTable.sha256.in_(sha256s), FileTable.dataset_id.in_(dataset_ids)
            )
        )
        return set(result.scalars().all())

    async def _sha256s(self, file_ids: list[str]) -> dict[str, str]:
        rows = await self.session.execute(select(FileTable.id, FileTable.sha256).where(any_of(FileTable.id, file_ids)))
        return dict(rows.tuples().all())

    async def tag_files(
        self,
        *,
        file_ids: list[str],
        tag: str,
        label: ModelTagType | None,
        source: TagSource,
    ) -> None:
        """Label the files' content positive / negative for `tag` (None clears it); every copy of the bytes follows."""
        hashes = await self._sha256s(file_ids)
        await PostgresTagRepository(self.session).label(
            target_type=TagTargetType.CONTENT,
            target_ids=list(set(hashes.values())),
            tag=tag,
            label=label,
            source=source,
        )

    async def set_tag_scores(self, *, tag: str, scores: dict[str, float], model: str) -> None:
        """Record `model`'s confidence that `tag` applies, keyed by file id (stored per content sha256)."""
        hashes = await self._sha256s(list(scores))
        by_hash = {hashes[file_id]: score for file_id, score in scores.items() if file_id in hashes}
        await PostgresTagRepository(self.session).score(
            target_type=TagTargetType.CONTENT, tag=tag, scores=by_hash, model=model
        )

    async def set_tags(self, *, file_id: str, tags: list[str], user_id: str) -> File | None:
        """Make the file content's positive tags exactly `tags`, as `user_id` (every copy follows)."""
        file = await self.get_file_by_id(file_id=file_id)
        if file is None:
            return None
        await PostgresTagRepository(self.session).set_tags(
            target_type=TagTargetType.CONTENT, target_id=file.sha256, tags=tags, source=TagSource.user(user_id)
        )
        return await self.get_file_by_id(file_id=file_id)

    async def toggle_tag(self, *, file_id: str, tag: str, tag_type: ModelTagType, user_id: str) -> File | None:
        """Toggle a user's label on one file's content: set it, or clear it if that label is already there."""
        file = await self.get_file_by_id(file_id=file_id)
        if file is None:
            return None
        current = file.tags if tag_type == ModelTagType.POSITIVE else file.negative_tags
        await self.tag_files(
            file_ids=[file_id],
            tag=tag,
            label=None if tag in current else tag_type,
            source=TagSource.user(user_id),
        )
        return await self.get_file_by_id(file_id=file_id)

    async def set_filetype(self, *, sha256: str, filetype: str, filetype_group: str, mime_type: str) -> list[str]:
        """Correct the filetype of every copy of this content; returns the corrected file ids."""
        result = await self.session.execute(
            update(FileTable)
            .where(FileTable.sha256 == sha256)
            .values(filetype=filetype, filetype_group=filetype_group, mime_type=mime_type)
            .returning(FileTable.id)
        )
        return list(result.scalars().all())

    async def text_sources(self, *, sha256s: list[str]) -> dict[str, str]:
        """`sha256 -> file_id` of one already-extracted copy of each of these bytes, where there is one."""
        if not sha256s:
            return {}
        rows = await self.session.execute(
            select(FileTable.sha256, FileTable.id)
            .where(any_of(FileTable.sha256, sha256s), FileTable.text_id.is_not(None))
            .distinct(FileTable.sha256)
            .order_by(FileTable.sha256, FileTable.date_created)
        )
        return dict(rows.tuples().all())

    async def find_duplicates(self, sha256: str, exclude_dataset_id: str | None = None) -> list[File]:
        """Find files with the same SHA256 hash (duplicates).

        Optionally exclude files from a specific dataset.
        """
        stmt = select(FileTable).where(FileTable.sha256 == sha256)

        if exclude_dataset_id:
            stmt = stmt.where(FileTable.dataset_id != exclude_dataset_id)

        result = await self.session.execute(stmt)
        return [File.model_validate(orm) for orm in result.scalars().all()]

    async def _count_files_by_dataset(
        self,
        dataset_id: str,
        *,
        path: str | None = None,
        query: str | None = None,
        filetype: str | None = None,
        filetype_group: str | None = None,
        is_mentions_checked: bool | None = None,
    ) -> int:
        """Count files in a dataset with optional path filtering and search."""
        stmt = select(func.count()).select_from(FileTable).where(FileTable.dataset_id == dataset_id)

        if path is not None:
            stmt = stmt.where(FileTable.folder_path == _folder(path))

        if query:
            stmt = stmt.where(_named(query))

        if filetype:
            stmt = stmt.where(FileTable.filetype == filetype)
        if filetype_group:
            stmt = stmt.where(FileTable.filetype_group == filetype_group)
        if is_mentions_checked is not None:
            stmt = stmt.where(_mentions_checked(is_checked=is_mentions_checked))

        result = await self.session.execute(stmt)
        return result.scalar_one()

    async def source_facets(self, *, dataset_ids: list[str] | None, precounted: bool = True) -> SourceFacets:
        """Counts of each `source_tags` / `message_states` value over files with searchable chunks.

        `precounted`: the dataset profiles' counts when current (see `search_facets`), else counted here.
        """
        facets: dict[str, list[SourceValueCount]] = {}
        for column in ("source_tags", "message_states"):
            if precounted:
                stored = await precounted_search_facets(
                    self.session, dataset_ids=dataset_ids, kind=FacetKind(column), order=_by_count("value")
                )
                if stored is not None:
                    facets[column] = [SourceValueCount(**facet) for facet in stored]
                    continue
            value = func.jsonb_array_elements_text(getattr(FileTable, column)).table_valued("value").alias("v")
            stmt = (
                select(value.c.value, func.count(distinct(FileTable.id)).label("file_count"))
                .select_from(FileTable)
                .join(value, literal(True))
                .where(_has_chunks())
                .group_by(value.c.value)
                .order_by(desc("file_count"), value.c.value.collate("C"))
            )
            if dataset_ids is not None:
                stmt = stmt.where(FileTable.dataset_id.in_(dataset_ids))
            rows = await self.session.execute(stmt)
            facets[column] = [SourceValueCount(value=v, file_count=n) for v, n in rows.tuples().all()]
        return SourceFacets(**facets)

    async def filetype_facets(
        self, *, dataset_ids: list[str] | None, attachments: bool = False, precounted: bool = True
    ) -> list[FiletypeFacet]:
        """Files per filetype (with its group), most first: files with searchable text, or email attachments.

        `precounted`: the dataset profiles' counts when current (see `search_facets`), else counted here.
        """
        if precounted:
            kind = FacetKind.ATTACHMENT_FILETYPES if attachments else FacetKind.FILETYPES
            stored = await precounted_search_facets(
                self.session, dataset_ids=dataset_ids, kind=kind, order=_by_count("filetype")
            )
            if stored is not None:
                return [FiletypeFacet(**facet) for facet in stored]
        file_count = func.count(FileTable.id).label("file_count")
        stmt = (
            select(FileTable.filetype_group, FileTable.filetype, file_count)
            .where(FileTable.is_attachment if attachments else _has_chunks())
            .group_by(FileTable.filetype_group, FileTable.filetype)
            .order_by(desc("file_count"), FileTable.filetype)
        )
        if dataset_ids is not None:
            stmt = stmt.where(FileTable.dataset_id.in_(dataset_ids))
        rows = (await self.session.execute(stmt)).tuples().all()
        return [
            FiletypeFacet(filetype_group=group or "unknown", filetype=filetype or "unknown", file_count=count)
            for group, filetype, count in rows
        ]

    async def filetype_group_map(self, *, dataset_id: str) -> dict[str, str]:
        """Each filetype among a dataset's files, and its filetype group."""
        stmt = (
            select(FileTable.filetype, FileTable.filetype_group)
            .where(FileTable.dataset_id == dataset_id, FileTable.filetype.is_not(None))
            .distinct()
        )
        return dict((await self.session.execute(stmt)).tuples().all())

    async def common_folder(self, *, dataset_ids: list[str] | None) -> str:
        """The deepest folder every file sits under -- where the collection was loaded from, not part of it."""
        stmt = select(func.min(FileTable.path.collate("C")), func.max(FileTable.path.collate("C")))
        if dataset_ids is not None:
            stmt = stmt.where(FileTable.dataset_id.in_(dataset_ids))
        first, last = (await self.session.execute(stmt)).one()
        if not first or not last:
            return "/"
        # The smallest and largest paths share exactly the prefix that every path shares.
        shared = os.path.commonprefix([first, last])
        return shared[: shared.rfind("/") + 1] or "/"

    async def searchable_coverage(self, *, dataset_ids: list[str] | None) -> list[FiletypeCoverage]:
        """Files per filetype group, and how many of them text search can reach (chunked text or an AI summary)."""
        has_text = _has_chunks()
        stmt = select(FileTable.filetype_group, func.count(), func.count().filter(has_text)).group_by(
            FileTable.filetype_group
        )
        if dataset_ids is not None:
            stmt = stmt.where(FileTable.dataset_id.in_(dataset_ids))
        rows = (await self.session.execute(stmt)).tuples().all()
        return sorted(
            (
                FiletypeCoverage(filetype_group=group or "unknown", file_count=files, searchable_count=searchable)
                for group, files, searchable in rows
            ),
            key=lambda coverage: (-coverage.file_count, coverage.filetype_group),
        )

    async def folder_summary(self, *, dataset_ids: list[str] | None, path: str, limit: int = 30) -> FolderListing:
        """Summarize the folder `path`: its direct subfolders, largest first, and the files directly in it.

        Subfolder counts include everything below each. Dates are the files' own timestamps, not when an
        email was sent.
        """
        prefix = "/" if path == "/" else path.rstrip("/") + "/"
        relative = func.substring(FileTable.path, len(prefix) + 1)
        child = case((func.strpos(relative, "/") > 0, func.split_part(relative, "/", 1)), else_=literal(""))
        stmt = (
            select(
                child,
                FileTable.filetype_group,
                func.count(),
                func.min(FileTable.date_created),
                func.max(FileTable.date_created),
            )
            .where(FileTable.path.startswith(prefix, autoescape=True))
            .group_by(child, FileTable.filetype_group)
        )
        if dataset_ids is not None:
            stmt = stmt.where(FileTable.dataset_id.in_(dataset_ids))
        folders: dict[str, FolderSummary] = {}
        loose: dict[str, int] = {}
        for name, group, count, first, last in (await self.session.execute(stmt)).tuples():
            group = group or "unknown"
            if not name:
                loose[group] = loose.get(group, 0) + count
                continue
            folder = folders.setdefault(name, FolderSummary(path=prefix + name, file_count=0))
            folder.file_count += count
            folder.filetype_group_counts[group] = count
            folder.date_first = min((d for d in (folder.date_first, first) if d), default=None)
            folder.date_last = max((d for d in (folder.date_last, last) if d), default=None)
        ranked = sorted(folders.values(), key=lambda folder: (-folder.file_count, folder.path.encode()))
        return FolderListing(folders=ranked[:limit], folder_count=len(folders), loose_files=loose)

    async def find_files(
        self,
        *,
        dataset_ids: list[str] | None,
        name: str | None = None,
        path_prefix: str | None = None,
        filetype_groups: list[str] | None = None,
        filetypes: list[str] | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 20,
    ) -> PaginatedFileResponse:
        """Files by metadata -- `name` anywhere in the filename or folder path -- newest first, with the total."""
        stmt = select(FileTable)
        if dataset_ids is not None:
            stmt = stmt.where(FileTable.dataset_id.in_(dataset_ids))
        if name:
            pattern = contains_pattern(name)
            stmt = stmt.where(or_(FileTable.filename.ilike(pattern), FileTable.path.ilike(pattern)))
        if path_prefix:
            stmt = stmt.where(FileTable.path.startswith(path_prefix, autoescape=True))
        if filetype_groups:
            stmt = stmt.where(FileTable.filetype_group.in_(filetype_groups))
        if filetypes:
            stmt = stmt.where(func.lower(FileTable.filetype).in_([filetype.lower() for filetype in filetypes]))
        if date_from:
            stmt = stmt.where(FileTable.date_created >= date_from)
        if date_to:
            stmt = stmt.where(FileTable.date_created < date_to)
        total = (await self.session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
        rows = await self.session.execute(
            stmt.order_by(FileTable.date_created.desc().nulls_last(), FileTable.id).limit(limit)
        )
        return PaginatedFileResponse(
            total=total, page=1, limit=limit, data=[File.model_validate(row) for row in rows.scalars()]
        )

    async def _child_folders(self, dataset_id: str, path: str) -> list[str]:
        """Names of the folders directly in `path`, in C order, one index probe each (archives excluded)."""
        prefix = _folder(path)
        names = list(
            (await self.session.execute(text(_CHILD_FOLDERS_SQL), {"dataset_id": dataset_id, "prefix": prefix}))
            .scalars()
            .all()
        )
        if not names:
            return []
        archives = set(
            (
                await self.session.execute(
                    select(FileTable.path).where(
                        FileTable.dataset_id == dataset_id, FileTable.path.in_([prefix + n for n in names])
                    )
                )
            ).scalars()
        )
        return [n for n in names if prefix + n not in archives]  # an archive's members show under the archive

    async def _list_files_slice(
        self,
        dataset_id: str,
        *,
        path: str | None,
        query: str | None,
        offset: int,
        limit: int,
        sort_by: FileInstanceSortField,
        sort_order: SortOrder | None,
        filetype: str | None = None,
        filetype_group: str | None = None,
        is_mentions_checked: bool | None = None,
    ) -> list[File]:
        """List files in a dataset, optionally scoped to a directory."""
        stmt = select(FileTable).where(FileTable.dataset_id == dataset_id)

        if path is not None:
            stmt = stmt.where(FileTable.folder_path == _folder(path))

        if query:
            stmt = stmt.where(_named(query))

        if filetype:
            stmt = stmt.where(FileTable.filetype == filetype)
        if filetype_group:
            stmt = stmt.where(FileTable.filetype_group == filetype_group)
        if is_mentions_checked is not None:
            stmt = stmt.where(_mentions_checked(is_checked=is_mentions_checked))

        sort_column = {
            FileInstanceSortField.FILENAME: FileTable.filename.collate("C"),
            FileInstanceSortField.DATE_CREATED: FileTable.date_created,
            FileInstanceSortField.DATE_LAST_UPDATED: FileTable.date_last_updated,
            FileInstanceSortField.SIZE: FileTable.size,
        }[sort_by]

        order = sort_column.desc() if sort_order == SortOrder.DESC else sort_column.asc()
        if sort_by != FileInstanceSortField.FILENAME:  # never null; NULLS LAST would rule out its index
            order = order.nulls_last()
        stmt = stmt.order_by(order, FileTable.id).offset(offset).limit(limit)

        result = await self.session.execute(stmt)
        return [File.model_validate(orm) for orm in result.scalars().all()]

    async def _fill_member_counts(self, entries: list[FileBrowserItem]) -> None:
        """Set `member_count` on entries with children -- archive members, email attachments (one grouped query)."""
        ids = [entry.id for entry in entries if entry.id]
        if not ids:
            return
        stmt = (
            select(FileTable.parent_id, func.count()).where(FileTable.parent_id.in_(ids)).group_by(FileTable.parent_id)
        )
        counts = dict((await self.session.execute(stmt)).tuples().all())
        for entry in entries:
            entry.member_count = counts.get(entry.id, 0)

    async def browse_directory(
        self,
        dataset_id: str,
        req: FileBrowserRequest,
    ) -> FileBrowserResponse:
        """Browse a directory or list all files in a dataset."""
        offset = (req.page - 1) * req.limit
        entries: list[FileBrowserItem] = []

        # Dataset-wide listing (no folders)
        if req.path is None:
            files = await self._list_files_slice(
                dataset_id,
                path=None,
                query=req.query,
                offset=offset,
                limit=req.limit,
                sort_by=req.sort_by,
                sort_order=req.sort_order,
                filetype=req.filetype,
                filetype_group=req.filetype_group,
                is_mentions_checked=req.is_mentions_checked,
            )

            entries.extend(file_browser_item(f) for f in files)

            await self._fill_member_counts(entries)
            total = await self._count_files_by_dataset(
                dataset_id,
                path=None,
                query=req.query,
                filetype=req.filetype,
                filetype_group=req.filetype_group,
                is_mentions_checked=req.is_mentions_checked,
            )

            return FileBrowserResponse(
                data=entries,
                page=req.page,
                limit=req.limit,
                total=total,
            )

        # Directory listing (folders + files)
        child_folders = await self._child_folders(dataset_id, req.path)
        folder_count = len(child_folders)

        # 1️⃣ Folders
        if offset < folder_count:
            folders = child_folders[offset : offset + req.limit]
            folder_limit = len(folders)
            entries.extend(folder_browser_item(path=req.path, name=name) for name in folders)
        else:
            folder_limit = 0

        # 2️⃣ Files
        remaining = req.limit - folder_limit
        if remaining > 0:
            file_offset = max(0, offset - folder_count)

            files = await self._list_files_slice(
                dataset_id,
                path=req.path,
                query=req.query,
                offset=file_offset,
                limit=remaining,
                sort_by=req.sort_by,
                sort_order=req.sort_order,
                filetype=req.filetype,
                filetype_group=req.filetype_group,
                is_mentions_checked=req.is_mentions_checked,
            )

            entries.extend(file_browser_item(f) for f in files)

        await self._fill_member_counts(entries)

        # Calculate total (folders + files in this directory)
        file_count = await self._count_files_by_dataset(
            dataset_id,
            path=req.path,
            query=req.query,
            filetype=req.filetype,
            filetype_group=req.filetype_group,
            is_mentions_checked=req.is_mentions_checked,
        )
        total = folder_count + file_count

        return FileBrowserResponse(
            data=entries,
            page=req.page,
            limit=req.limit,
            total=total,
        )

    async def get_text_sizes(self, dataset_id: str) -> dict[str, TextSize]:
        """How much extracted text each filetype holds so far.

        A filetype with over `TEXT_SIZE_SAMPLE` texts has its size scaled up from about that many: a text's id is a
        hash of its content, so those with the lowest ids are a random sample.
        """
        has_text = (FileTable.dataset_id == dataset_id, FileTable.text_id.is_not(None))
        held = await self.session.execute(
            select(FileTable.filetype, func.count()).where(*has_text).group_by(FileTable.filetype)
        )
        files = dict(held.tuples().all())
        if not files:
            return {}
        sample_ends = {
            filetype: f"{int(0xFFFFFFFF * TEXT_SIZE_SAMPLE / count):08x}" if count > TEXT_SIZE_SAMPLE else None
            for filetype, count in files.items()
        }
        measured = select(FileTable.filetype, func.avg(func.octet_length(ExtractedTextTable.content))).join(
            ExtractedTextTable, ExtractedTextTable.id == FileTable.text_id
        )
        average: dict[str, float] = {}
        for end in set(sample_ends.values()):
            wanted = or_(*(FileTable.filetype.is_not_distinct_from(t) for t, e in sample_ends.items() if e == end))
            # on both sides: Postgres doesn't carry the limit over the join, and would read every text there is
            in_sample = () if end is None else (FileTable.text_id < end, ExtractedTextTable.id < end)
            rows = await self.session.execute(
                measured.where(*has_text, wanted, *in_sample).group_by(FileTable.filetype)
            )
            average.update(rows.tuples().all())
        return {
            filetype or "none": TextSize(files=count, bytes=round(count * average.get(filetype, 0)))
            for filetype, count in files.items()
        }

    async def get_ocr_pages(
        self, dataset_id: str, *, files: FiletypeSelection | None = None, read_before: FiletypeSelection | None = None
    ) -> OcrPages:
        """What OCR has to read: the scanned pages text extraction recorded, those staging counted, and the images.

        Args:
            dataset_id: The dataset.
            files: The files OCR is set to read (every PDF and image when omitted).
            read_before: The files its earlier runs were set to read (all of them when omitted). They picked the
                images worth reading among those; any other type's still have to be.
        """
        ocr, text_run = aliased(EnrichmentTable), aliased(EnrichmentTable)
        unfinished = [ProcessingStatus.PENDING, ProcessingStatus.PROCESSING]
        is_pdf, is_image = FileTable.filetype == "pdf", FileTable.filetype_group == "image"
        own_scans = FileTable.metadata_["image_pages"]
        scanned = case(
            (func.jsonb_typeof(own_scans) == "array", func.jsonb_array_length(own_scans)),
            else_=func.coalesce(func.cardinality(ExtractedTextTable.image_pages), 0),
        )
        pages_in_pdf = func.coalesce(FileTable.metadata_["page_count"].as_integer(), ExtractedTextTable.page_count)
        is_read = func.cardinality(ExtractedTextTable.ocr_pages) > 0
        is_unread_pdf = and_(
            is_pdf, FileTable.text_id.is_(None), or_(text_run.id.is_(None), text_run.status.in_(unfinished))
        )

        def of_file(run: type[EnrichmentTable], enrichment_type: EnrichmentType) -> ColumnElement[bool]:
            return and_(
                run.enrichable_id == FileTable.id,
                run.enrichable_type == EnrichableType.FILE,
                run.enrichment_type == enrichment_type,
            )

        stmt = (
            select(
                FileTable.filetype_group,
                FileTable.filetype,
                func.coalesce(func.sum(scanned).filter(is_pdf), 0).label("scans"),
                func.coalesce(func.sum(scanned).filter(is_pdf, is_read), 0).label("scans_read"),
                func.coalesce(func.sum(pages_in_pdf).filter(is_pdf), 0).label("pages"),
                func.coalesce(func.sum(pages_in_pdf).filter(is_unread_pdf), 0).label("unread_pages"),
                func.count().filter(is_unread_pdf, pages_in_pdf.is_(None)).label("uncounted_pdfs"),
                func.count().filter(is_image).label("images"),
                func.count().filter(is_image, ocr.id.is_not(None)).label("images_queued"),
                func.count().filter(is_image, ocr.id.is_not(None), ocr.status.not_in(unfinished)).label("images_read"),
                func.count(ocr.id).label("queued"),
                func.count(ocr.id).filter(ocr.status.in_(unfinished)).label("waiting"),
            )
            .select_from(FileTable)
            .outerjoin(ExtractedTextTable, ExtractedTextTable.id == FileTable.text_id)
            .outerjoin(ocr, of_file(ocr, EnrichmentType.OCR))
            .outerjoin(text_run, of_file(text_run, EnrichmentType.TEXT_EXTRACTION))
            .where(FileTable.dataset_id == dataset_id, or_(is_image, is_pdf))
            .group_by(FileTable.filetype_group, FileTable.filetype)
        )
        filetypes = (await self.session.execute(stmt)).all()
        has_started = any(row.queued for row in filetypes)

        def is_among(row: Row, selection: FiletypeSelection | None) -> bool:
            return selection is None or selection.reads(row.filetype or "none", group=row.filetype_group)

        wanted = [row for row in filetypes if is_among(row, files)]
        looked_at = [row for row in wanted if has_started and is_among(row, read_before)]
        new = [row for row in wanted if row not in looked_at]
        return OcrPages(
            scanned=sum(int(row.scans) for row in wanted),
            pages=sum(int(row.pages) for row in wanted),
            images=sum(row.images_queued for row in looked_at) + sum(row.images for row in new),
            read=sum(int(row.scans_read) + row.images_read for row in wanted),
            unread_pages=sum(int(row.unread_pages) for row in wanted),
            uncounted_pdfs=sum(row.uncounted_pdfs for row in wanted),
            are_images_chosen=has_started and not any(row.images for row in new),
            is_over=has_started and not new and not any(row.waiting for row in wanted),
        )

    async def count_candidates(
        self,
        dataset_id: str,
        *,
        min_scores: Mapping[str, float],
        files: Mapping[EnrichmentType, FiletypeSelection] | None = None,
        is_ocr_left: bool = True,
    ) -> CandidateCounts:
        """How many files look like what OCR, identity documents and emblems read, by the scores saved so far.

        A count is known once every image has its score (blank, tiny and unreadable ones never get one) and, for
        identity documents, every text is checked with none left for OCR to add.
        """
        embedding = aliased(EnrichmentTable)
        is_image = FileTable.filetype_group == "image"
        gets_no_score = func.coalesce(embedding.status.in_([ProcessingStatus.SKIPPED, ProcessingStatus.FAILED]), False)
        reads_like_one = func.coalesce(ExtractedTextTable.is_identity_document_candidate, False)
        is_unchecked = and_(
            ExtractedTextTable.id.is_not(None), ExtractedTextTable.is_identity_document_candidate.is_(None)
        )

        def looks_like(tag: str) -> ColumnElement[bool]:
            is_scored = and_(
                FileTable.tag_scores[tag].astext.cast(Float) >= min_scores[tag], ~FileTable.negative_tags.has_key(tag)
            )
            return or_(FileTable.tags.has_key(tag), func.coalesce(is_scored, False))

        def is_waiting(tag: str) -> ColumnElement[bool]:
            return and_(is_image, ~FileTable.tag_scores.has_key(tag), ~gets_no_score)

        stmt = (
            select(
                FileTable.filetype_group,
                FileTable.filetype,
                func.count().filter(is_image, looks_like(HAS_TEXT_TAG)),
                func.count().filter(is_waiting(HAS_TEXT_TAG)),
                func.count().filter(is_image, looks_like(EMBLEM_TAG)),
                func.count().filter(is_waiting(EMBLEM_TAG)),
                func.count().filter(or_(looks_like(IDENTITY_DOCUMENT_TAG), reads_like_one)),
                func.count().filter(or_(is_waiting(IDENTITY_DOCUMENT_TAG), is_unchecked)),
            )
            .select_from(FileTable)
            .outerjoin(ExtractedTextTable, ExtractedTextTable.id == FileTable.text_id)
            .outerjoin(
                embedding,
                and_(
                    embedding.enrichable_id == FileTable.id,
                    embedding.enrichable_type == EnrichableType.FILE,
                    embedding.enrichment_type == EnrichmentType.IMAGE_EMBEDDING,
                ),
            )
            .where(FileTable.dataset_id == dataset_id, or_(is_image, FileTable.filetype == "pdf"))
            .group_by(FileTable.filetype_group, FileTable.filetype)
        )
        rows = (await self.session.execute(stmt)).all()

        def counted(step: EnrichmentType, position: int) -> int | None:
            """The candidates of a step among the files it is set to read; None while some still wait for a score."""
            selection = (files or {}).get(step)
            read = [
                counts[position : position + 2]
                for group, filetype, *counts in rows
                if selection is None or selection.reads(filetype or "none", group=group)
            ]
            return None if any(waiting for _, waiting in read) else sum(found for found, _ in read)

        return CandidateCounts(
            images_with_text=counted(EnrichmentType.OCR, 0),
            emblems=counted(EnrichmentType.EMBLEM_DETECTION, 2),
            identity_documents=None if is_ocr_left else counted(EnrichmentType.IDENTITY_DOCUMENT, 4),
        )

    async def get_dataset_inventory(self, dataset_id: str) -> dict:
        """Get a complete breakdown of the dataset by group and type."""
        stmt = (
            select(
                FileTable.filetype_group,
                FileTable.filetype,
                func.count().label("count"),  # not count(id): counting rows lets the filetype index answer alone
                func.sum(FileTable.size).label("total_size"),
            )
            .where(FileTable.dataset_id == dataset_id)
            .group_by(FileTable.filetype_group, FileTable.filetype)
        )

        result = await self.session.execute(stmt)
        inventory: dict[str, dict] = {}
        for group, filetype, count, total_size in result.tuples().all():
            entry = inventory.setdefault(group or "other", {"count": 0, "size_bytes": 0, "extensions": {}})
            entry["count"] += count
            entry["size_bytes"] += int(total_size or 0)
            entry["extensions"][filetype or "none"] = count

        return inventory
