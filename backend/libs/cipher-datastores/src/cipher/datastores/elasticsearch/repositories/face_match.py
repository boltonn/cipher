"""Face matches on Elasticsearch: the face review queue. Each document is the `FaceMatch` Postgres returns."""

from typing import override

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.face_match import FaceMatchRepository
from cipher.datastores.elasticsearch.indices import FACE_MATCHES
from cipher.datastores.elasticsearch.read_model import (
    bool_query,
    document,
    from_source,
    get_source,
    search_page,
    term,
)
from cipher.datastores.elasticsearch.sync import Projection
from cipher.datastores.registry import planned
from cipher.schemas._base.common import SortOrder
from cipher.schemas.identity.face_match import (
    FaceMatch,
    FaceMatchCreate,
    FaceMatchReview,
    FaceMatchSearchParameters,
    MatchSortField,
    PaginatedFaceMatchesResponse,
)
from elasticsearch import AsyncElasticsearch


async def _build(session: AsyncSession, ids: list[str]) -> list[tuple[str, dict]]:
    rows = (await session.execute(text("SELECT * FROM face_match WHERE id = ANY(:ids)"), {"ids": ids})).mappings()
    return [(row["id"], document(FaceMatch.model_validate(dict(row)))) for row in rows]


FACE_MATCH_PROJECTION = Projection(
    spec=FACE_MATCHES,
    repository="face_match",
    build=_build,
    all_ids_sql="SELECT id FROM face_match",
    changed_sql=("SELECT id FROM face_match WHERE date_updated > :since",),
    tables=frozenset({"face_match"}),
)


class ElasticsearchFaceMatchRepository(FaceMatchRepository):
    """Face-match reads over the `cipher-face-matches` index."""

    def __init__(self, *, client: AsyncElasticsearch):
        self.client = client
        self.index = FACE_MATCHES.alias

    @override
    async def get_match_by_id(self, match_id: str) -> FaceMatch | None:
        source = await get_source(self.client, self.index, match_id)
        return from_source(source, FaceMatch) if source else None

    @override
    async def list_matches(self, request: FaceMatchSearchParameters) -> PaginatedFaceMatchesResponse:
        filters = [*term("face_id", request.face_id), *term("person_id", request.person_id)]
        filters += term("status", request.status)
        if request.min_similarity is not None:
            filters.append({"range": {"similarity_score": {"gte": request.min_similarity}}})
        column = "date_created" if request.sort_by == MatchSortField.DATE_CREATED else "similarity_score"
        direction = "desc" if request.sort_order == SortOrder.DESC else "asc"
        found = await search_page(
            self.client,
            self.index,
            query=bool_query(filters=filters),
            sort=[{column: direction}, {"id": "asc"}],
            page=request.page,
            limit=request.limit,
        )
        return PaginatedFaceMatchesResponse(
            total=found.total,
            page=request.page,
            limit=request.limit,
            data=[from_source(source, FaceMatch) for source in found.sources],
        )

    @override
    @planned
    async def create_matches_batch(self, matches: list[FaceMatchCreate]) -> None:
        raise NotImplementedError

    @override
    @planned
    async def resolve_match(self, match_id: str, review: FaceMatchReview) -> FaceMatch | None:
        raise NotImplementedError
