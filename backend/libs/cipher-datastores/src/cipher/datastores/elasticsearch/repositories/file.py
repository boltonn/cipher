"""Files on Elasticsearch: lookups, folder browsing, metadata search and facets.

Each document is the `File` the Postgres repository returns, plus `search`: the folder it sits in
and every folder above it (so a folder's direct subfolders are one aggregation), whether text search
can reach it (chunked text, or an AI summary of its text or bytes), how many files were found inside it, and its creation time
in microseconds (aggregations on dates round to milliseconds; on a long they are exact).
"""

import os
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.file import FileRepository, file_browser_item, folder_browser_item
from cipher.datastores.elasticsearch.indices import FILES
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    get_source,
    search_page,
    term,
    terms,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.registry import planned
from cipher.schemas._base.common import ModelTagType
from cipher.schemas.content.search import FiletypeFacet, SourceFacets, SourceValueCount
from cipher.schemas.ingestion.enrichment import EnrichmentType, FiletypeSelection
from cipher.schemas.ingestion.estimation import CandidateCounts, OcrPages, TextSize
from cipher.schemas.ingestion.file import (
    File,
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
from cipher.schemas.interaction.tag import TagSource
from elasticsearch import AsyncElasticsearch

_MAX_BUCKETS = 65_536
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


_ROWS = """
SELECT f.*,
       (EXISTS (SELECT 1 FROM chunk c WHERE c.text_id = f.text_id)
        OR (f.text_id IS NULL AND EXISTS (SELECT 1 FROM chunk c WHERE c.sha256 = f.sha256))) AS has_text,
       (SELECT count(*) FROM file child WHERE child.parent_id = f.id) AS member_count
FROM file f WHERE f.id = ANY(:ids)
"""


def _folders(path: str | None) -> tuple[str | None, list[str]]:
    """The folder a path sits in and every folder above it, each ending in `/`."""
    if not path:
        return None, []
    ancestors = [path[: i + 1] for i, char in enumerate(path) if char == "/"]
    return (ancestors[-1] if ancestors else None), ancestors


def _micros(value: datetime | None) -> int | None:
    return None if value is None else (value - _EPOCH) // timedelta(microseconds=1)


def _from_micros(value: float | None) -> datetime | None:
    return None if value is None else _EPOCH + timedelta(microseconds=int(value))


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    docs = []
    for row in (await session.execute(text(_ROWS), {"ids": ids})).mappings():
        file = File.model_validate(dict(row))
        folder, ancestors = _folders(file.path)
        docs.append(
            (
                file.id,
                document(
                    file,
                    folder=folder,
                    ancestors=ancestors,
                    has_text=row["has_text"],
                    member_count=row["member_count"],
                    filetype_lower=file.filetype.lower(),
                    date_created_us=_micros(file.date_created),
                    table_sheets=row["table_sheets"],
                    has_table_sheets=row["table_sheets"] is not None,
                    date_loaded=row["date_loaded"].isoformat() if row["date_loaded"] else None,
                ),
            )
        )
    return docs


FILE_PROJECTION = Projection(
    spec=FILES,
    repository="file",
    build=_build,
    all_ids_sql="SELECT id FROM file",
    dataset_ids_sql="SELECT id FROM file WHERE dataset_id = :dataset_id",
    changed_sql=(
        "SELECT id FROM file WHERE date_updated > :since",
        "SELECT parent_id FROM file WHERE date_updated > :since AND parent_id IS NOT NULL",
        "SELECT f.id FROM chunk c JOIN file f ON f.text_id = c.text_id WHERE c.date_updated > :since",
        "SELECT f.id FROM chunk c JOIN file f ON f.sha256 = c.sha256 AND f.text_id IS NULL "
        "WHERE c.sha256 IS NOT NULL AND c.date_updated > :since",
    ),
    tables=frozenset({"file", "chunk"}),
)


def _prefix(path: str) -> str:
    return "/" if path == "/" else path.rstrip("/") + "/"


def _wildcard_contains(value: str) -> str:
    return "*" + re.sub(r"([\\*?])", r"\\\1", value) + "*"


def _contains(fields: list[str], value: str | None) -> list[dict]:
    """Case-insensitive substring match on any of `fields` (Postgres ILIKE '%value%')."""
    if not value:
        return []
    pattern = _wildcard_contains(value)
    clauses = [{"wildcard": {name: {"value": pattern, "case_insensitive": True}}} for name in fields]
    return [bool_query(should=clauses, minimum_should_match=1)]


def _subfolder_pattern(prefix: str) -> str:
    """A terms-aggregation `include` regex for folders directly below `prefix`."""
    return re.sub(r'([.?+*|{}\[\]()"\\#@&<>~])', r"\\\1", prefix) + "[^/]+/"


def _dataset_filter(dataset_ids: list[str] | None) -> list[dict]:
    return terms("dataset_id", dataset_ids)


class ElasticsearchFileRepository(FileRepository):
    """File reads over the `cipher-files` index."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = FILES.alias

    async def _files(self, *, query: dict, sort: list, limit: int, page: int = 1) -> tuple[list[File], int]:
        found = await search_page(self.client, self.index, query=query, sort=sort, page=page, limit=limit)
        return [from_source(source, File) for source in found.sources], found.total

    @override
    async def get_file_by_id(self, file_id: str) -> File | None:
        source = await get_source(self.client, self.index, file_id)
        return from_source(source, File) if source else None

    @override
    async def list_children(self, *, parent_id: str, limit: int = 500, attachments_only: bool = False) -> list[File]:
        filters: list[dict] = [{"term": {"parent_id": parent_id}}]
        if attachments_only:
            filters.append({"term": {"is_attachment": True}})
        files, _ = await self._files(
            query=bool_query(filters=filters),
            sort=[{"path": "asc"}, {"id": "asc"}],
            limit=limit,
        )
        return files

    @override
    async def sha256s_in_datasets(self, *, sha256s: list[str], dataset_ids: list[str]) -> set[str]:
        if not sha256s or not dataset_ids:
            return set()
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=[*terms("sha256", sha256s), *terms("dataset_id", dataset_ids)]),
            size=0,
            aggs={"found": {"terms": {"field": "sha256", "size": len(sha256s)}}},
        )
        return {bucket["key"] for bucket in response["aggregations"]["found"]["buckets"]}

    @override
    async def source_facets(self, *, dataset_ids: list[str] | None) -> SourceFacets:
        order = [{"_count": "desc"}, {"_key": "asc"}]
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=[*_dataset_filter(dataset_ids), {"term": {"search.has_text": True}}]),
            size=0,
            aggs={
                column: {"terms": {"field": column, "size": _MAX_BUCKETS, "order": order}}
                for column in ("source_tags", "message_states")
            },
        )
        aggs = response["aggregations"]
        return SourceFacets(
            **{
                column: [SourceValueCount(value=b["key"], file_count=b["doc_count"]) for b in aggs[column]["buckets"]]
                for column in ("source_tags", "message_states")
            }
        )

    @override
    async def filetype_facets(self, *, dataset_ids: list[str] | None, attachments: bool = False) -> list[FiletypeFacet]:
        which = {"term": {"is_attachment": True}} if attachments else {"term": {"search.has_text": True}}
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=[*_dataset_filter(dataset_ids), which]),
            size=0,
            aggs={
                "groups": {
                    "terms": {"field": "filetype_group", "size": _MAX_BUCKETS, "missing": ""},
                    "aggs": {"types": {"terms": {"field": "filetype", "size": _MAX_BUCKETS, "missing": ""}}},
                }
            },
        )
        facets = [
            FiletypeFacet(
                filetype_group=group["key"] or "unknown",
                filetype=kind["key"] or "unknown",
                file_count=kind["doc_count"],
            )
            for group in response["aggregations"]["groups"]["buckets"]
            for kind in group["types"]["buckets"]
        ]
        return sorted(facets, key=lambda facet: (-facet.file_count, facet.filetype))

    @override
    async def common_folder(self, *, dataset_ids: list[str] | None) -> str:
        query = bool_query(filters=[*_dataset_filter(dataset_ids), {"exists": {"field": "path"}}])
        ends = []
        for order in ("asc", "desc"):
            response = await self.client.search(
                index=self.index, query=query, sort=[{"path": order}], size=1, source_includes=["path"]
            )
            hits = response["hits"]["hits"]
            if not hits:
                return "/"
            ends.append(hits[0]["_source"]["path"])
        shared = os.path.commonprefix(ends)
        return shared[: shared.rfind("/") + 1] or "/"

    @override
    async def searchable_coverage(self, *, dataset_ids: list[str] | None) -> list[FiletypeCoverage]:
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=_dataset_filter(dataset_ids)),
            size=0,
            aggs={
                "groups": {
                    "terms": {"field": "filetype_group", "size": _MAX_BUCKETS, "missing": ""},
                    "aggs": {"searchable": {"filter": {"term": {"search.has_text": True}}}},
                }
            },
        )
        return sorted(
            (
                FiletypeCoverage(
                    filetype_group=bucket["key"] or "unknown",
                    file_count=bucket["doc_count"],
                    searchable_count=bucket["searchable"]["doc_count"],
                )
                for bucket in response["aggregations"]["groups"]["buckets"]
            ),
            key=lambda coverage: (-coverage.file_count, coverage.filetype_group),
        )

    @override
    async def folder_summary(self, *, dataset_ids: list[str] | None, path: str, limit: int = 30) -> FolderListing:
        prefix = _prefix(path)
        by_group = {
            "terms": {"field": "filetype_group", "size": _MAX_BUCKETS, "missing": ""},
            "aggs": {
                "first": {"min": {"field": "search.date_created_us"}},
                "last": {"max": {"field": "search.date_created_us"}},
            },
        }
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=[*_dataset_filter(dataset_ids), {"term": {"search.ancestors": prefix}}]),
            size=0,
            aggs={
                "folders": {
                    "terms": {
                        "field": "search.ancestors",
                        "include": _subfolder_pattern(prefix),
                        "size": _MAX_BUCKETS,
                    },
                    "aggs": {"groups": by_group},
                },
                "loose": {"filter": {"term": {"search.folder": prefix}}, "aggs": {"groups": by_group}},
            },
        )
        aggs = response["aggregations"]
        folders = []
        for bucket in aggs["folders"]["buckets"]:
            groups = bucket["groups"]["buckets"]
            firsts = [g["first"]["value"] for g in groups if g["first"]["value"] is not None]
            lasts = [g["last"]["value"] for g in groups if g["last"]["value"] is not None]
            folders.append(
                FolderSummary(
                    path=bucket["key"].rstrip("/"),
                    file_count=bucket["doc_count"],
                    filetype_group_counts={g["key"] or "unknown": g["doc_count"] for g in groups},
                    date_first=_from_micros(min(firsts, default=None)),
                    date_last=_from_micros(max(lasts, default=None)),
                )
            )
        loose: dict[str, int] = {}
        for group in aggs["loose"]["groups"]["buckets"]:
            loose[group["key"] or "unknown"] = loose.get(group["key"] or "unknown", 0) + group["doc_count"]
        ranked = sorted(folders, key=lambda folder: (-folder.file_count, folder.path.encode()))
        return FolderListing(folders=ranked[:limit], folder_count=len(folders), loose_files=loose)

    @override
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
        filters = [*_dataset_filter(dataset_ids), *_contains(["filename", "path"], name)]
        if path_prefix:
            filters.append({"prefix": {"path": path_prefix}})
        if filetype_groups:
            filters += terms("filetype_group", filetype_groups)
        if filetypes:
            filters += terms("search.filetype_lower", [filetype.lower() for filetype in filetypes])
        if date_from or date_to:
            bounds = {"gte": date_from, "lt": date_to}
            filters.append({"range": {"date_created": {k: v.isoformat() for k, v in bounds.items() if v}}})
        files, total = await self._files(
            query=bool_query(filters=filters),
            sort=[{"date_created": {"order": "desc", "missing": "_last"}}, {"id": "asc"}],
            limit=limit,
        )
        return PaginatedFileResponse(total=total, page=1, limit=limit, data=files)

    async def _subfolders(self, dataset_id: str, prefix: str) -> list[str]:
        """Names of the folders directly in `prefix`, byte order, without archives (their members show under them)."""
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=[{"term": {"dataset_id": dataset_id}}, {"term": {"search.ancestors": prefix}}]),
            size=0,
            aggs={
                "folders": {
                    "terms": {
                        "field": "search.ancestors",
                        "include": _subfolder_pattern(prefix),
                        "size": _MAX_BUCKETS,
                        "order": {"_key": "asc"},
                    }
                }
            },
        )
        paths = [bucket["key"].rstrip("/") for bucket in response["aggregations"]["folders"]["buckets"]]
        archives: set[str] = set()
        for start in range(0, len(paths), 10_000):
            batch = paths[start : start + 10_000]
            hits = await self.client.search(
                index=self.index,
                query=bool_query(filters=[{"term": {"dataset_id": dataset_id}}, *terms("path", batch)]),
                size=len(batch),
                source_includes=["path"],
            )
            archives.update(hit["_source"]["path"] for hit in hits["hits"]["hits"])
        return [path.removeprefix(prefix) for path in sorted(paths, key=str.encode) if path not in archives]

    async def _browse_files(self, dataset_id: str, req: FileBrowserRequest, *, offset: int, limit: int):  # noqa: ANN202
        filters = [{"term": {"dataset_id": dataset_id}}, *_contains(["filename"], req.query)]
        filters += [*term("filetype", req.filetype), *term("filetype_group", req.filetype_group)]
        if req.path is not None:
            filters.append({"term": {"search.folder": _prefix(req.path)}})
        column = {
            FileInstanceSortField.FILENAME: "filename",
            FileInstanceSortField.DATE_CREATED: "date_created",
            FileInstanceSortField.DATE_LAST_UPDATED: "date_last_updated",
            FileInstanceSortField.SIZE: "size",
        }[req.sort_by]
        direction = "desc" if req.sort_order == SortOrder.DESC else "asc"
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=filters),
            sort=[{column: {"order": direction, "missing": "_last"}}, {"id": "asc"}],
            from_=offset,
            size=limit,
            track_total_hits=True,
        )
        items = [
            file_browser_item(from_source(hit["_source"], File), member_count=hit["_source"]["search"]["member_count"])
            for hit in response["hits"]["hits"]
        ]
        return items, response["hits"]["total"]["value"]

    @override
    async def browse_directory(self, dataset_id: str, req: FileBrowserRequest) -> FileBrowserResponse:
        offset = (req.page - 1) * req.limit
        path = req.path
        folders = [] if path is None else await self._subfolders(dataset_id, _prefix(path))
        entries = [folder_browser_item(path=path or "", name=name) for name in folders[offset : offset + req.limit]]
        remaining = req.limit - len(entries)
        files, file_count = await self._browse_files(
            dataset_id, req, offset=max(0, offset - len(folders)), limit=max(remaining, 0)
        )
        entries += files
        total = len(folders) + file_count
        return FileBrowserResponse(
            data=entries,
            page=req.page,
            limit=req.limit,
            total=total,
        )

    @override
    @planned
    async def upsert_file(self, file_data: FileCreate) -> File:
        raise NotImplementedError

    @override
    @planned
    async def tag_files(
        self,
        *,
        file_ids: list[str],
        tag: str,
        label: ModelTagType | None,
        source: TagSource,
    ) -> None:
        raise NotImplementedError

    @override
    @planned
    async def set_tags(self, *, file_id: str, tags: list[str], user_id: str) -> File | None:
        raise NotImplementedError

    @override
    @planned
    async def toggle_tag(self, *, file_id: str, tag: str, tag_type: ModelTagType, user_id: str) -> File | None:
        raise NotImplementedError

    @override
    @planned
    async def set_filetype(self, *, sha256: str, filetype: str, filetype_group: str, mime_type: str) -> list[str]:
        raise NotImplementedError

    @override
    @planned
    async def get_text_sizes(self, dataset_id: str) -> dict[str, TextSize]:
        raise NotImplementedError

    @override
    @planned
    async def get_ocr_pages(
        self, dataset_id: str, *, files: FiletypeSelection | None = None, read_before: FiletypeSelection | None = None
    ) -> OcrPages:
        raise NotImplementedError

    @override
    @planned
    async def count_candidates(
        self,
        dataset_id: str,
        *,
        min_scores: Mapping[str, float],
        files: Mapping[EnrichmentType, FiletypeSelection] | None = None,
        is_ocr_left: bool = True,
    ) -> CandidateCounts:
        raise NotImplementedError

    @override
    @planned
    async def get_dataset_inventory(self, dataset_id: str) -> dict:
        raise NotImplementedError
