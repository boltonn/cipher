"""Faces on Elasticsearch: lookups, the face grid's filters and similarity search.

Each document is the `Face` the Postgres repository returns (embedding under `search`), plus what
the grid joins in: the image's first-file uri, the assigned person's name and verification, the best
pending candidate, the datasets the image is in, pending candidate person ids and the face's pixel
size. Similarity search is `knn` on BBQ-quantized vectors, rescored on the float vectors.
"""

from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.face import FaceRepository, face_public
from cipher.datastores.elasticsearch.indices import FACES
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    inner_product,
    knn_query,
    search_page,
    term,
    terms,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.registry import planned
from cipher.schemas._base.common import SortOrder, UriResponse
from cipher.schemas.identity.face import (
    DEFAULT_FACE_SIMILARITY,
    BaseFaceSearchParameters,
    Face,
    FaceAssignment,
    FaceCreate,
    FaceIdKnnSearchRequest,
    FacePublic,
    FaceRepresentativeSuggestions,
    FaceRepresentativeUpdate,
    FaceSimilarityResult,
    FaceSimilaritySearchRequest,
    FaceSortField,
    PaginatedFaceSimilarityResponse,
    PaginatedFacesResponse,
)
from elasticsearch import AsyncElasticsearch, NotFoundError

_ROWS = """
SELECT f.*, f.embedding::real[] AS embedding_values,
       least((f.bounding_box->>'width')::float * i.width, (f.bounding_box->>'height')::float * i.height) AS min_size,
       first.uri, first.mime_type, p.display_name AS person_name,
       top.person_id AS candidate_person_id, cp.display_name AS candidate_person_name,
       (SELECT coalesce(array_agg(DISTINCT person_id), '{}') FROM face_match
        WHERE face_id = f.id AND status = 'PENDING') AS pending_person_ids
FROM face f
JOIN image i ON i.id = f.image_id
LEFT JOIN LATERAL (SELECT uri, mime_type FROM file WHERE sha256 = f.image_id ORDER BY id LIMIT 1) first ON true
LEFT JOIN entity p ON p.id = f.person_id
LEFT JOIN LATERAL (
    SELECT person_id FROM face_match WHERE face_id = f.id AND status = 'PENDING'
    ORDER BY similarity_score DESC, id LIMIT 1
) top ON true
LEFT JOIN entity cp ON cp.id = top.person_id
WHERE f.id = ANY(:ids)
"""


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    docs = []
    for row in (await session.execute(text(_ROWS), {"ids": ids})).mappings():
        face = Face.model_validate({**row, "embedding": None})
        listed = (
            face_public(
                face,
                uri=row["uri"],
                person_name=row["person_name"],
                candidate_person_id=row["candidate_person_id"],
                candidate_person_name=row["candidate_person_name"],
            ).model_dump(mode="json")
            if row["uri"]
            else None
        )
        docs.append(
            (
                face.id,
                document(
                    face,
                    embedding=row["embedding_values"],
                    dataset_ids=row["dataset_ids"],
                    pending_person_ids=row["pending_person_ids"],
                    min_size=row["min_size"],
                    listed=listed,
                    is_listed=listed is not None,
                    uri={"uri": row["uri"], "mime_type": row["mime_type"]} if row["uri"] else None,
                ),
            )
        )
    return docs


FACE_PROJECTION = Projection(
    spec=FACES,
    repository="face",
    build=_build,
    all_ids_sql="SELECT id FROM face",
    dataset_ids_sql="SELECT id FROM face WHERE dataset_ids @> ARRAY[cast(:dataset_id AS text)]",
    changed_sql=(
        "SELECT id FROM face WHERE date_updated > :since",
        "SELECT f.id FROM face f JOIN image i ON i.id = f.image_id WHERE i.date_updated > :since",
        "SELECT face_id FROM face_match WHERE date_updated > :since",
        "SELECT f.id FROM face f JOIN entity e ON e.id = f.person_id WHERE e.date_updated > :since "
        "UNION SELECT m.face_id FROM face_match m JOIN entity e ON e.id = m.person_id WHERE e.date_updated > :since",
    ),
    tables=frozenset({"face", "image", "file", "face_match", "entity"}),
)


def _filters(request: BaseFaceSearchParameters) -> list[dict]:
    rejected = {"exists": {"field": "date_rejected"}}
    filters = [rejected if request.rejected_only else bool_query(must_not=[rejected])]
    filters += [*term("image_id", request.image_id), *term("person_id", request.person_id)]
    if request.unassigned_only:
        filters.append(bool_query(must_not=[{"exists": {"field": "person_id"}}]))
    if request.representative_only:
        filters.append({"term": {"is_representative": True}})
    if request.min_quality is not None:
        filters.append({"range": {"quality_score": {"gte": request.min_quality}}})
    if request.min_size is not None:
        filters.append({"range": {"search.min_size": {"gte": request.min_size}}})
    if request.person_ids:
        filters.append(
            bool_query(
                should=[
                    *terms("person_id", request.person_ids),
                    *terms("search.pending_person_ids", request.person_ids),
                ],
                minimum_should_match=1,
            )
        )
    if request.datasets:
        filters += terms("search.dataset_ids", request.datasets)
    return filters


def _listed(source: dict) -> FacePublic:
    return FacePublic.model_validate(source["search"]["listed"])


class ElasticsearchFaceRepository(FaceRepository):
    """Face reads over the `cipher-faces` index."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = FACES.alias

    async def _get(self, face_id: str, *, includes: list[str]) -> dict | None:
        try:
            return (await self.client.get(index=self.index, id=face_id, source_includes=includes))["_source"]
        except NotFoundError:
            return None

    async def _listed(self, *, query: dict, sort: list, page: int, limit: int) -> tuple[list[dict], int]:
        found = await search_page(
            self.client,
            self.index,
            query=bool_query(filters=[query, {"term": {"search.is_listed": True}}]),
            sort=sort,
            page=page,
            limit=limit,
            source_excludes=["search.embedding"],
        )
        return found.sources, found.total

    @override
    async def get_face_by_id(self, face_id: str) -> Face | None:
        source = await self._get(face_id, includes=["*"])
        if source is None:
            return None
        return from_source({**source, "embedding": source["search"]["embedding"]}, Face)

    @override
    async def get_face_uri(self, face_id: str) -> UriResponse | None:
        source = await self._get(face_id, includes=["search.uri"])
        uri = source and source.get("search", {}).get("uri")
        return UriResponse.model_validate(uri) if uri else None

    @override
    async def get_image_ids(self, face_ids: list[str]) -> list[str]:
        if not face_ids:
            return []
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=terms("id", face_ids)),
            size=0,
            aggs={"images": {"terms": {"field": "image_id", "size": len(face_ids), "order": {"_key": "asc"}}}},
        )
        return [bucket["key"] for bucket in response["aggregations"]["images"]["buckets"]]

    @override
    async def get_representative_faces(self, person_id: str) -> list[FacePublic]:
        sources, _ = await self._listed(
            query=bool_query(filters=[{"term": {"person_id": person_id}}, {"term": {"is_representative": True}}]),
            sort=[{"is_primary": "desc"}, {"id": "asc"}],
            page=1,
            limit=10_000,
        )
        return [_listed(source) for source in sources]

    @override
    async def avatar_face_ids(self, person_ids: list[str]) -> dict[str, str]:
        if not person_ids:
            return {}
        response = await self.client.search(
            index=self.index,
            query=bool_query(filters=[{"terms": {"person_id": person_ids}}, {"term": {"is_representative": True}}]),
            sort=[{"is_primary": "desc"}, {"quality_score": {"order": "desc", "missing": "_last"}}, {"id": "asc"}],
            collapse={"field": "person_id"},
            source={"includes": ["id", "person_id"]},
            size=len(person_ids),
        )
        return {hit["_source"]["person_id"]: hit["_source"]["id"] for hit in response["hits"]["hits"]}

    @override
    async def search_faces(self, request: BaseFaceSearchParameters) -> PaginatedFacesResponse:
        column = {
            FaceSortField.DATE_CREATED: "date_created",
            FaceSortField.QUALITY: "quality_score",
            FaceSortField.DETECTION_CONFIDENCE: "detection_confidence",
        }.get(request.sort_by, "quality_score")
        direction = "desc" if request.sort_order == SortOrder.DESC else "asc"
        filters = _filters(request)
        sources, _ = await self._listed(
            query=bool_query(filters=filters),
            sort=[{column: {"order": direction, "missing": "_last"}}, {"id": "asc"}],
            page=request.page,
            limit=request.limit,
        )
        total = (await self.client.count(index=self.index, query=bool_query(filters=filters)))["count"]
        return PaginatedFacesResponse(
            total=total, page=request.page, limit=request.limit, data=[_listed(source) for source in sources]
        )

    @override
    async def search_similar_faces(
        self, request: FaceSimilaritySearchRequest | FaceIdKnnSearchRequest
    ) -> PaginatedFaceSimilarityResponse:
        filters = _filters(request)
        if isinstance(request, FaceIdKnnSearchRequest):
            source = await self._get(request.face_id, includes=["search.embedding"])
            embedding: list[float] | None = (source or {}).get("search", {}).get("embedding")
            if embedding is None:
                return PaginatedFaceSimilarityResponse(total=0, page=1, limit=request.limit, data=[])
            filters.append(bool_query(must_not=[{"term": {"id": request.face_id}}]))
        else:
            embedding = request.embedding
        query = knn_query(
            embedding=embedding,
            filters=filters,
            min_similarity=request.min_similarity,
            wanted=request.page * request.limit,
        )
        response = await self.client.search(
            index=self.index,
            query=query,
            post_filter={"term": {"search.is_listed": True}},
            sort=["_score", {"id": "asc"}],
            from_=(request.page - 1) * request.limit,
            size=request.limit,
            track_total_hits=True,
            source_excludes=["search.embedding"],
        )
        total = response["hits"]["total"]["value"]
        return PaginatedFaceSimilarityResponse(
            total=total,
            page=request.page,
            limit=request.limit,
            data=[
                FaceSimilarityResult(
                    **_listed(hit["_source"]).model_dump(), similarity_score=inner_product(hit["_score"])
                )
                for hit in response["hits"]["hits"]
            ],
        )

    @override
    @planned
    async def add_face(self, face: FaceCreate) -> Face:
        raise NotImplementedError

    @override
    @planned
    async def assign_person(
        self, face_id: str, assignment: FaceAssignment, *, reviewed_by: str | None = None
    ) -> Face | None:
        raise NotImplementedError

    @override
    @planned
    async def image_ids_for_person(self, person_id: str) -> list[str]:
        raise NotImplementedError

    @override
    @planned
    async def set_representative(self, face_id: str, data: FaceRepresentativeUpdate) -> Face | None:
        raise NotImplementedError

    @override
    @planned
    async def reject_faces(self, face_ids: list[str], *, reviewed_by: str | None = None) -> int:
        raise NotImplementedError

    @override
    @planned
    async def unreject_faces(self, face_ids: list[str], *, min_similarity: float = DEFAULT_FACE_SIMILARITY) -> int:
        raise NotImplementedError

    @override
    @planned
    async def auto_reject_similar(
        self,
        *,
        exemplar_ids: list[str] | None = None,
        image_ids: list[str] | None = None,
        min_similarity: float = DEFAULT_FACE_SIMILARITY,
    ) -> list[str]:
        raise NotImplementedError

    @override
    @planned
    async def delete_face(self, face_id: str) -> bool:
        raise NotImplementedError

    @override
    @planned
    async def suggest_representatives(self, person_id: str) -> FaceRepresentativeSuggestions:
        raise NotImplementedError

    @override
    @planned
    async def potential_matches_for_person(
        self,
        person_id: str,
        *,
        min_similarity: float = DEFAULT_FACE_SIMILARITY,
        limit: int = 10_000,
        dataset_id: str | None = None,
    ) -> list[tuple[str, float]]:
        raise NotImplementedError
