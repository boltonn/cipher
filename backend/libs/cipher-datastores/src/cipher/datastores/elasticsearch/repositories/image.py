"""Images on Elasticsearch: one document per distinct image (sha256), with its files folded in.

Each document is the `Image` the Postgres repository returns for its first file, plus `search`: the
files holding it (nested, so a dataset and a file type must match the same file), the datasets holding
it (`image.dataset_ids`, flat for the dataset filter inside kNN), unlabelled model
scores per tag (nested, from `tag`), the stored score copy used for sorting, and the first file's uri.
A similarity search is `knn` on the BBQ-quantized vectors, rescored on the float vectors: it ranks the
`WINDOW` (`vector_search.py`) nearest images, then sorts them by similarity or date.
"""

from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.image import ImageRepository
from cipher.datastores.elasticsearch.indices import FILES, IMAGES
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    inner_product,
    knn_query,
    search_page,
    terms,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.registry import planned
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
from cipher.schemas.ingestion.file import File
from cipher.schemas.interaction.tag import BLANK_TAG
from elasticsearch import AsyncElasticsearch, NotFoundError

_ROWS = """
SELECT i.*, i.embedding::real[] AS embedding_values, first.id AS file_id, first.uri, first.mime_type,
       to_char(i.date_taken, 'YYYY-MM') AS month
FROM image i
LEFT JOIN LATERAL (SELECT id, uri, mime_type FROM file WHERE sha256 = i.id ORDER BY id LIMIT 1) first ON true
WHERE i.id = ANY(:ids)
"""
_FILES = "SELECT sha256, id, dataset_id, filetype FROM file WHERE sha256 = ANY(:ids)"
_PREDICTIONS = """
SELECT target_id, tag, score FROM tag
WHERE target_type = 'content' AND target_id = ANY(:ids) AND score IS NOT NULL
"""


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    files: dict[str, list] = {}
    for row in (await session.execute(text(_FILES), {"ids": ids})).mappings():
        files.setdefault(row["sha256"], []).append(row)
    predictions: dict[str, list[dict]] = {}
    for row in (await session.execute(text(_PREDICTIONS), {"ids": ids})).mappings():
        predictions.setdefault(row["target_id"], []).append({"tag": row["tag"], "score": row["score"]})
    docs = []
    for row in (await session.execute(text(_ROWS), {"ids": ids})).mappings():
        image = ImagePublic.model_validate(dict(row))
        held_by = files.get(image.id, [])
        docs.append(
            (
                image.id,
                document(
                    image,
                    embedding=row["embedding_values"],
                    file_ids=[f["id"] for f in held_by],
                    dataset_ids=row["dataset_ids"],
                    files=[{"dataset_id": f["dataset_id"], "filetype": f["filetype"]} for f in held_by],
                    predictions=predictions.get(image.id, []),
                    scores=[{"tag": tag, "score": score} for tag, score in image.tag_scores.items()],
                    month=row["month"],
                    uri={"uri": row["uri"], "mime_type": row["mime_type"]},
                ),
            )
        )
    return docs


IMAGE_PROJECTION = Projection(
    spec=IMAGES,
    repository="image",
    build=_build,
    all_ids_sql="SELECT id FROM image",
    dataset_ids_sql="SELECT id FROM image WHERE dataset_ids @> ARRAY[cast(:dataset_id AS text)]",
    changed_sql=(
        "SELECT id FROM image WHERE date_updated > :since",
        "SELECT DISTINCT i.id FROM file f JOIN image i ON i.id = f.sha256 WHERE f.date_updated > :since",
        "SELECT DISTINCT i.id FROM tag t JOIN image i ON i.id = t.target_id "
        "WHERE t.target_type = 'content' AND t.date_updated > :since",
    ),
    tables=frozenset({"image", "file", "tag"}),
)


def _nested(path: str, query: dict) -> dict:
    return {"nested": {"path": path, "query": query}}


def _predicted(tags: list[str], *, min_tag_score: float, is_positive: bool) -> dict:
    """Unlabelled for, and scored at least (or below) `min_tag_score` on, any of `tags`."""
    score = {"gte" if is_positive else "lt": min_tag_score}
    unlabelled = [
        bool_query(
            filters=[
                _nested(
                    "search.predictions",
                    bool_query(
                        filters=[
                            {"term": {"search.predictions.tag": tag}},
                            {"range": {"search.predictions.score": score}},
                        ]
                    ),
                )
            ],
            must_not=[{"term": {"tags": tag}}, {"term": {"negative_tags": tag}}],
        )
        for tag in tags
    ]
    return bool_query(should=unlabelled, minimum_should_match=1)


def _filters(request: BaseImageSearchParameters) -> list[dict]:
    """The Postgres filters: file-level ones must hold for one file; a prediction counts only while unlabelled."""
    filters = []
    filters += terms("search.dataset_ids", request.datasets or None)
    if request.filetypes:
        same_file = [*terms("search.files.dataset_id", request.datasets or None)]
        same_file += terms("search.files.filetype", request.filetypes)
        filters.append(_nested("search.files", bool_query(filters=same_file)))
    if request.date_from or request.date_to:
        bounds = {"gte": request.date_from, "lte": request.date_to}
        filters.append({"range": {"date_taken": {k: v.isoformat() for k, v in bounds.items() if v}}})
    if request.hides_blank:
        filters.append(bool_query(must_not=[{"term": {"tags": BLANK_TAG}}]))
    for tags, labels, is_positive in ((request.tags, "tags", True), (request.negative_tags, "negative_tags", False)):
        if not tags:
            continue
        labelled = bool_query(filters=terms(labels, tags))
        if request.is_verified:
            filters.append(labelled)
            continue
        predicted = _predicted(tags, min_tag_score=request.min_tag_score, is_positive=is_positive)
        if request.is_verified is False:
            filters.append(predicted)
        else:
            filters.append(bool_query(should=[labelled, predicted], minimum_should_match=1))
    return filters


def _date_sort(order: SortOrder) -> list[dict]:
    return [{"date_taken": {"order": "desc" if order == SortOrder.DESC else "asc", "missing": "_last"}}]


_WITH_EMBEDDING = ["*", "search.embedding"]


def _with_embedding(source: dict) -> dict:
    """An `Image` source: the stored fields plus the embedding kept under `search`."""
    return {**source, "embedding": source.get("search", {}).get("embedding")}


class ElasticsearchImageRepository(ImageRepository):
    """Image reads over the `cipher-images` index (and `cipher-files` for an image's files)."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = IMAGES.alias

    async def _by_file_id(self, file_id: str) -> dict | None:
        response = await self.client.search(
            index=self.index, query={"term": {"search.file_ids": file_id}}, size=1, source_includes=_WITH_EMBEDDING
        )
        hits = response["hits"]["hits"]
        return hits[0]["_source"] if hits else None

    @override
    async def get_image_by_id(self, image_id: str) -> Image | None:
        try:
            source = (await self.client.get(index=self.index, id=image_id, source_includes=_WITH_EMBEDDING))["_source"]
        except NotFoundError:
            return None
        return from_source(_with_embedding(source), Image) if source["file_id"] else None

    @override
    async def get_image_by_file_id(self, file_id: str) -> Image | None:
        source = await self._by_file_id(file_id)
        return from_source({**_with_embedding(source), "file_id": file_id}, Image) if source else None

    @override
    async def get_files_for_image(self, image_id: str) -> list[File]:

        found = await search_page(
            self.client, FILES.alias, query={"term": {"sha256": image_id}}, sort=[{"id": "asc"}], limit=10_000
        )
        return [from_source(source, File) for source in found.sources]

    @override
    async def get_image_uri(self, image_id: str) -> UriResponse | None:
        try:
            response = await self.client.get(index=self.index, id=image_id, source_includes=["search.uri"])
        except NotFoundError:
            return None
        uri = response["_source"]["search"]["uri"]
        return UriResponse.model_validate(uri) if uri["uri"] else None

    @override
    async def get_embedding_by_image_id(self, image_id: str) -> list[float] | None:
        try:
            response = await self.client.get(index=self.index, id=image_id, source_includes=["search.embedding"])
        except NotFoundError:
            return None
        return response["_source"].get("search", {}).get("embedding")

    @override
    async def get_embeddings(self, image_ids: list[str]) -> dict[str, list[float]]:
        if not image_ids:
            return {}
        found = await self.client.mget(index=self.index, ids=image_ids, source_includes=["search.embedding"])
        return {
            doc["_id"]: embedding
            for doc in found["docs"]
            if doc.get("found") and (embedding := doc["_source"].get("search", {}).get("embedding")) is not None
        }

    @override
    async def get_filetypes(self, datasets: list[str] | None = None) -> list[str]:
        scope = bool_query(filters=terms("search.files.dataset_id", datasets or None))
        response = await self.client.search(
            index=self.index,
            size=0,
            aggs={
                "files": {
                    "nested": {"path": "search.files"},
                    "aggs": {
                        "scoped": {
                            "filter": scope,
                            "aggs": {
                                "types": {
                                    "terms": {
                                        "field": "search.files.filetype",
                                        "size": 10_000,
                                        "order": {"_key": "asc"},
                                    }
                                }
                            },
                        }
                    },
                }
            },
        )
        return [b["key"] for b in response["aggregations"]["files"]["scoped"]["types"]["buckets"]]

    @override
    async def get_tags(self, datasets: list[str] | None = None) -> list[str]:
        scope = terms("search.dataset_ids", datasets or None)
        by_name = {"size": 10_000, "order": {"_key": "asc"}}
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=scope),
            size=0,
            aggs={
                "labelled": {"terms": {"field": "tags", **by_name}},
                "rejected": {"terms": {"field": "negative_tags", **by_name}},
                "scored": {
                    "nested": {"path": "search.scores"},
                    "aggs": {"tags": {"terms": {"field": "search.scores.tag", **by_name}}},
                },
            },
        )
        aggregations = response["aggregations"]
        buckets = [
            *aggregations["labelled"]["buckets"],
            *aggregations["rejected"]["buckets"],
            *aggregations["scored"]["tags"]["buckets"],
        ]
        return sorted({bucket["key"] for bucket in buckets}, key=lambda tag: tag.encode())

    @override
    async def capture_months(self, *, datasets: list[str] | None) -> CaptureMonths:
        scope = terms("search.dataset_ids", datasets or None)
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=scope),
            size=0,
            aggs={
                "months": {"terms": {"field": "search.month", "size": 100_000, "order": {"_key": "asc"}}},
                "undated": {"missing": {"field": "date_taken"}},
            },
        )
        aggs = response["aggregations"]
        return CaptureMonths(
            months=[MonthCount(month=b["key"], files=b["doc_count"]) for b in aggs["months"]["buckets"]],
            undated=aggs["undated"]["doc_count"],
        )

    @override
    async def search_images(self, request: BaseImageSearchParameters) -> PaginatedImagesResponse:
        if request.sort_by == ImageSortField.TAG_SCORE and request.tags and not request.is_verified:
            tag = request.tags[0]
            sort = [
                {
                    "search.scores.score": {
                        "order": "desc" if request.sort_order == SortOrder.DESC else "asc",
                        "missing": "_last",
                        "nested": {"path": "search.scores", "filter": {"term": {"search.scores.tag": tag}}},
                    }
                }
            ]
        else:
            sort = _date_sort(request.sort_order)
        found = await search_page(
            self.client,
            self.index,
            query=bool_query(filters=_filters(request)),
            sort=[*sort, {"id": "asc"}],
            page=request.page,
            limit=request.limit,
            source_excludes=["search"],
        )
        return PaginatedImagesResponse(
            total=found.total,
            page=request.page,
            limit=request.limit,
            data=[from_source({**source, "file_id": None}, ImagePublic) for source in found.sources],
        )

    @override
    async def search_similar_images(self, request: ImageSimilaritySearchRequest) -> PaginatedImageSimilarityResponse:
        query = knn_query(
            embedding=request.embedding,
            filters=_filters(request),
            min_similarity=request.min_similarity,
            wanted=request.page * request.limit,
        )
        by_similarity = request.sort_by == ImageSortField.SIMILARITY
        sort = ["_score", {"id": "asc"}] if by_similarity else [*_date_sort(request.sort_order), {"id": "asc"}]
        response = await self.client.search(
            index=self.index,
            query=query,
            sort=sort,
            from_=(request.page - 1) * request.limit,
            size=request.limit,
            track_total_hits=True,
            track_scores=True,
            source_excludes=["search"],
        )
        total = response["hits"]["total"]["value"]
        return PaginatedImageSimilarityResponse(
            total=total,
            page=request.page,
            limit=request.limit,
            data=[
                ImageSimilarityResult(
                    **from_source({**hit["_source"], "file_id": None}, ImagePublic).model_dump(),
                    similarity_score=inner_product(hit["_score"]),
                )
                for hit in response["hits"]["hits"]
            ],
        )

    @override
    @planned
    async def delete_image(self, image_id: str) -> bool:
        raise NotImplementedError

    @override
    @planned
    async def update_image(self, image_id: str, data: ImageUpdate, *, user_id: str) -> Image | None:
        raise NotImplementedError

    @override
    @planned
    async def tag_images(
        self, *, image_ids: list[str], tag: str, tag_type: ModelTagType | None, user_id: str
    ) -> ImageTagResult:
        raise NotImplementedError

    @override
    @planned
    async def annotate_images(
        self, *, tag: str, positive: list[str], negative: list[str], cleared: list[str], user_id: str
    ) -> ImageTagResult:
        raise NotImplementedError

    @override
    @planned
    async def upsert_image(self, image: ImageCreate, file_id: str) -> Image:
        raise NotImplementedError
