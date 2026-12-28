from typing import Annotated

from fastapi import Depends, Form
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.api.deps.connections import SessionDep
from cipher.datastores.base.emblem import EmblemRepository
from cipher.datastores.base.enrichment import EnrichmentRepository
from cipher.datastores.base.graph_analytics import GraphAnalyticsRepository
from cipher.datastores.base.group import GroupRepository
from cipher.datastores.base.identity_document import IdentityDocumentRepository
from cipher.datastores.base.translation import TranslationRepository
from cipher.datastores.postgres.repositories.database_metrics import PostgresDatabaseMetricsRepository
from cipher.datastores.postgres.repositories.emblem import PostgresEmblemRepository
from cipher.datastores.postgres.repositories.enrichment import (
    PostgresEnrichmentRepository,
)
from cipher.datastores.postgres.repositories.enrichment_run import (
    PostgresEnrichmentRunRepository,
)
from cipher.datastores.postgres.repositories.graph_analytics import PostgresGraphAnalyticsRepository
from cipher.datastores.postgres.repositories.group import PostgresGroupRepository
from cipher.datastores.postgres.repositories.identity_document import PostgresIdentityDocumentRepository
from cipher.datastores.postgres.repositories.translation import PostgresTranslationRepository
from cipher.schemas._base.common import SortOrder
from cipher.schemas.content.image import ImageSimilaritySearchParameters, ImageSortField
from cipher.schemas.identity.face import FaceSimilaritySearchParameters, FaceSortField


async def end_transactions(*repositories: object) -> None:
    """Give back the connections of repositories that only read: a search lane that is done, a chat between tools.

    A route ends its own transaction with `RequestTransaction.commit`.
    """
    sessions = {id(s): s for r in repositories if isinstance(s := getattr(r, "session", None), AsyncSession)}
    for session in sessions.values():
        if session.in_transaction():
            try:
                await session.commit()
            except Exception:  # noqa: BLE001 -- a failed transaction can only be rolled back
                await session.rollback()


async def get_emblem_repository(session: SessionDep) -> EmblemRepository:
    """Get EmblemRepository."""
    return PostgresEmblemRepository(session=session)


async def get_enrichment_repository(session: SessionDep) -> EnrichmentRepository:
    """Dependency injector for PostgresEnrichmentRepository."""
    return PostgresEnrichmentRepository(session=session)


async def get_graph_analytics_repository(session: SessionDep) -> GraphAnalyticsRepository:
    """Dependency injector for PostgresGraphAnalyticsRepository."""
    return PostgresGraphAnalyticsRepository(session=session)


async def get_group_repository(session: SessionDep) -> GroupRepository:
    """Dependency injector for PostgresGroupRepository."""
    return PostgresGroupRepository(session=session)


async def get_identity_document_repository(session: SessionDep) -> IdentityDocumentRepository:
    """Dependency injector for PostgresIdentityDocumentRepository."""
    return PostgresIdentityDocumentRepository(session=session)


async def get_translation_repository(session: SessionDep) -> TranslationRepository:
    """Dependency injector for PostgresTranslationRepository."""
    return PostgresTranslationRepository(session=session)


async def get_enrichment_run_repository(session: SessionDep) -> PostgresEnrichmentRunRepository:
    """Dependency injector for PostgresEnrichmentRunRepository."""
    return PostgresEnrichmentRunRepository(session=session)


async def get_database_metrics_repository(session: SessionDep) -> PostgresDatabaseMetricsRepository:
    """Dependency injector for PostgresDatabaseMetricsRepository."""
    return PostgresDatabaseMetricsRepository(session=session)


EmblemRepositoryDep = Annotated[EmblemRepository, Depends(get_emblem_repository)]
EnrichmentRepositoryDep = Annotated[EnrichmentRepository, Depends(get_enrichment_repository)]
GraphAnalyticsRepositoryDep = Annotated[GraphAnalyticsRepository, Depends(get_graph_analytics_repository)]
GroupRepositoryDep = Annotated[GroupRepository, Depends(get_group_repository)]
IdentityDocumentRepositoryDep = Annotated[IdentityDocumentRepository, Depends(get_identity_document_repository)]
TranslationRepositoryDep = Annotated[TranslationRepository, Depends(get_translation_repository)]
EnrichmentRunRepositoryDep = Annotated[PostgresEnrichmentRunRepository, Depends(get_enrichment_run_repository)]
DatabaseMetricsRepositoryDep = Annotated[PostgresDatabaseMetricsRepository, Depends(get_database_metrics_repository)]


def image_similarity_params_form(
    page: Annotated[int, Form(ge=1)],
    limit: Annotated[int, Form(ge=1, le=100)] = 10,
    sort_by: Annotated[str, Form(alias="sortBy")] = ImageSortField.SIMILARITY,
    sort_order: Annotated[SortOrder, Form(alias="sortOrder")] = SortOrder.DESC,
    min_similarity: Annotated[float | None, Form(alias="minSimilarity", ge=0.0, le=1.0)] = None,
    date_from: Annotated[str | None, Form(alias="dateFrom")] = None,
    date_to: Annotated[str | None, Form(alias="dateTo")] = None,
    datasets: Annotated[list[str] | None, Form()] = None,
    filetypes: Annotated[list[str] | None, Form()] = None,
    tags: Annotated[list[str] | None, Form()] = None,
    negative_tags: Annotated[list[str] | None, Form(alias="negativeTags")] = None,
    is_verified: Annotated[bool | None, Form(alias="isVerified")] = None,
    min_tag_score: Annotated[float, Form(alias="minTagScore", ge=0.0, le=1.0)] = 0.5,
):
    """Dependency injector for ImageSimilaritySearchParameters from form data.

    This tricks FastAPI into accepting form data for complex objects where you
    are using FastAPI's Form() function for individual fields but still want to
    receive a single object in your route function.
    """
    return ImageSimilaritySearchParameters.model_validate(
        {
            "limit": limit,
            "page": page,
            "sort_by": sort_by,
            "sort_order": sort_order,
            "min_similarity": min_similarity,
            "date_from": date_from,
            "date_to": date_to,
            "datasets": datasets,
            "filetypes": filetypes,
            "tags": tags,
            "negative_tags": negative_tags,
            "is_verified": is_verified,
            "min_tag_score": min_tag_score,
        }
    )


ImageSimilaritySearchFormParametersDep = Annotated[
    ImageSimilaritySearchParameters, Depends(image_similarity_params_form)
]


def face_similarity_params_form(
    page: Annotated[int, Form(ge=1)],
    limit: Annotated[int, Form(ge=1, le=100)] = 10,
    sort_by: Annotated[str, Form(alias="sortBy")] = FaceSortField.SIMILARITY,
    sort_order: Annotated[SortOrder, Form(alias="sortOrder")] = SortOrder.DESC,
    min_similarity: Annotated[float | None, Form(alias="minSimilarity", ge=0.0, le=1.0)] = None,
):
    """Dependency injector for FaceSimilaritySearchParameters from form data.

    This tricks FastAPI into accepting form data for complex objects where you
    are using FastAPI's Form() function for individual fields but still want to
    receive a single object in your route function.
    """
    return FaceSimilaritySearchParameters.model_validate(
        {
            "limit": limit,
            "page": page,
            "sort_by": sort_by,
            "sort_order": sort_order,
            "min_similarity": min_similarity,
        }
    )


FaceSimilaritySearchFormParametersDep = Annotated[FaceSimilaritySearchParameters, Depends(face_similarity_params_form)]


__all__ = [
    "EmblemRepositoryDep",
    "end_transactions",
    "get_emblem_repository",
    "get_enrichment_repository",
    "get_enrichment_run_repository",
    "ImageSimilaritySearchFormParametersDep",
    "FaceSimilaritySearchFormParametersDep",
    "DatabaseMetricsRepositoryDep",
    "EnrichmentRepositoryDep",
    "EnrichmentRunRepositoryDep",
    "GraphAnalyticsRepositoryDep",
    "GroupRepositoryDep",
    "IdentityDocumentRepositoryDep",
    "TranslationRepositoryDep",
]
