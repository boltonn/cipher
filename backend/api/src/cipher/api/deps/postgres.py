from typing import Annotated

from fastapi import Depends, Form
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.api.deps.connections import DatastoresDep, SessionDep
from cipher.datastores.postgres.repositories.comment import PostgresCommentRepository
from cipher.datastores.postgres.repositories.database_metrics import PostgresDatabaseMetricsRepository
from cipher.datastores.postgres.repositories.dataset import PostgresDatasetRepository
from cipher.datastores.postgres.repositories.dataset_profile import PostgresDatasetProfileRepository
from cipher.datastores.postgres.repositories.enrichment import (
    PostgresEnrichmentRepository,
)
from cipher.datastores.postgres.repositories.enrichment_run import (
    PostgresEnrichmentRunRepository,
)
from cipher.datastores.postgres.repositories.entity import PostgresEntityRepository
from cipher.datastores.postgres.repositories.entity_match import PostgresEntityMatchRepository
from cipher.datastores.postgres.repositories.entity_relationship_candidate import (
    PostgresRelationshipCandidateRepository,
)
from cipher.datastores.postgres.repositories.event import PostgresEventRepository
from cipher.datastores.postgres.repositories.extracted_text import PostgresExtractedTextRepository
from cipher.datastores.postgres.repositories.face import PostgresFaceRepository
from cipher.datastores.postgres.repositories.face_match import PostgresFaceMatchRepository
from cipher.datastores.postgres.repositories.file import PostgresFileRepository
from cipher.datastores.postgres.repositories.graph import PostgresGraphRepository
from cipher.datastores.postgres.repositories.graph_analytics import PostgresGraphAnalyticsRepository
from cipher.datastores.postgres.repositories.group import PostgresGroupRepository
from cipher.datastores.postgres.repositories.identity_document import PostgresIdentityDocumentRepository
from cipher.datastores.postgres.repositories.image import PostgresImageRepository
from cipher.datastores.postgres.repositories.location import PostgresLocationRepository
from cipher.datastores.postgres.repositories.mention import PostgresMentionRepository
from cipher.datastores.postgres.repositories.mention_relationship import PostgresMentionRelationshipRepository
from cipher.datastores.postgres.repositories.name_suggestion import PostgresNameSuggestionRepository
from cipher.datastores.postgres.repositories.person import PostgresPersonRepository
from cipher.datastores.postgres.repositories.search_record import PostgresSearchRecordRepository
from cipher.datastores.postgres.repositories.table_mapping import PostgresTableMappingRepository
from cipher.datastores.postgres.repositories.tag import PostgresTagRepository
from cipher.datastores.postgres.repositories.translation import PostgresTranslationRepository
from cipher.datastores.postgres.repositories.user import PostgresUserRepository
from cipher.schemas._base.common import SortOrder
from cipher.schemas.content.image import Image, ImageSimilaritySearchParameters, ImageSortField
from cipher.schemas.identity.face import Face, FaceSimilaritySearchParameters, FaceSortField
from cipher.schemas.identity.face_match import FaceMatch
from cipher.schemas.identity.person import Person
from cipher.schemas.ingestion.dataset import Dataset
from cipher.schemas.ingestion.enrichment import Enrichment
from cipher.schemas.ingestion.file import File
from cipher.schemas.ingestion.user import User, UserDatasetAccess
from cipher.schemas.interaction.comment import Comment


async def end_transactions(*repositories: object) -> None:
    """Commit each repository's open transaction before a slow non-database step (an LLM call).

    A request's session otherwise holds its first query's transaction -- and its locks -- until the
    response ends, minutes for a streamed chat, which stalls migrations and every query queued behind them.
    """
    sessions = {id(s): s for r in repositories if isinstance(s := getattr(r, "session", None), AsyncSession)}
    for session in sessions.values():
        if session.in_transaction():
            try:
                await session.commit()
            except Exception:  # noqa: BLE001 -- a failed transaction can only be rolled back
                await session.rollback()


async def get_dataset_repository(session: SessionDep) -> PostgresDatasetRepository:
    """Dependency injector for PostgresDatasetRepository."""
    return PostgresDatasetRepository(session=session)


async def get_enrichment_repository(session: SessionDep) -> PostgresEnrichmentRepository:
    """Dependency injector for PostgresEnrichmentRepository."""
    return PostgresEnrichmentRepository(session=session)


async def get_file_repository(session: SessionDep) -> PostgresFileRepository:
    """Dependency injector for PostgresFileRepository."""
    return PostgresFileRepository(session=session)


async def get_enrichment_run_repository(session: SessionDep) -> PostgresEnrichmentRunRepository:
    """Dependency injector for PostgresEnrichmentRunRepository."""
    return PostgresEnrichmentRunRepository(session=session)


async def get_extracted_text_repository(session: SessionDep) -> PostgresExtractedTextRepository:
    """Dependency injector for PostgresExtractedTextRepository."""
    return PostgresExtractedTextRepository(session=session)


async def get_search_record_repository(session: SessionDep) -> PostgresSearchRecordRepository:
    """Dependency injector for PostgresSearchRecordRepository."""
    return PostgresSearchRecordRepository(session=session)


async def get_dataset_profile_repository(session: SessionDep) -> PostgresDatasetProfileRepository:
    """Dependency injector for PostgresDatasetProfileRepository."""
    return PostgresDatasetProfileRepository(session=session)


async def get_image_repository(session: SessionDep) -> PostgresImageRepository:
    """Dependency injector for PostgresImageRepository."""
    return PostgresImageRepository(session=session)


async def get_database_metrics_repository(session: SessionDep) -> PostgresDatabaseMetricsRepository:
    """Dependency injector for PostgresDatabaseMetricsRepository."""
    return PostgresDatabaseMetricsRepository(session=session)


async def get_user_repository(session: SessionDep) -> PostgresUserRepository:
    """Dependency injector for PostgresUserRepository."""
    return PostgresUserRepository(session=session)


async def get_face_repository(session: SessionDep) -> PostgresFaceRepository:
    """Dependency injector for PostgresFaceRepository."""
    return PostgresFaceRepository(session=session)


async def get_person_repository(session: SessionDep) -> PostgresPersonRepository:
    """Dependency injector for PostgresPersonRepository."""
    return PostgresPersonRepository(session=session)


async def get_comment_repository(session: SessionDep) -> PostgresCommentRepository:
    """Dependency injector for PostgresCommentRepository."""
    return PostgresCommentRepository(session=session)


async def get_face_match_repository(session: SessionDep) -> PostgresFaceMatchRepository:
    """Dependency injector for PostgresFaceMatchRepository."""
    return PostgresFaceMatchRepository(session=session)


async def get_entity_repository(session: SessionDep) -> PostgresEntityRepository:
    """Dependency injector for PostgresEntityRepository."""
    return PostgresEntityRepository(session=session)


async def get_mention_repository(session: SessionDep) -> PostgresMentionRepository:
    """Dependency injector for PostgresMentionRepository."""
    return PostgresMentionRepository(session=session)


async def get_location_repository(session: SessionDep) -> PostgresLocationRepository:
    """Dependency injector for PostgresLocationRepository."""
    return PostgresLocationRepository(session=session)


async def get_graph_repository(session: SessionDep, stores: DatastoresDep) -> PostgresGraphRepository:
    """The graph repository for writes: Postgres, or Neo4j traversal over Postgres (it inherits the writes)."""
    from cipher.api.deps.datastores import graph_repository

    repository = graph_repository(session, stores=stores)
    return repository if isinstance(repository, PostgresGraphRepository) else PostgresGraphRepository(session=session)


async def get_graph_analytics_repository(session: SessionDep) -> PostgresGraphAnalyticsRepository:
    """Dependency injector for PostgresGraphAnalyticsRepository."""
    return PostgresGraphAnalyticsRepository(session=session)


async def get_group_repository(session: SessionDep) -> PostgresGroupRepository:
    """Dependency injector for PostgresGroupRepository."""
    return PostgresGroupRepository(session=session)


async def get_relationship_candidate_repository(session: SessionDep) -> PostgresRelationshipCandidateRepository:
    """Dependency injector for PostgresRelationshipCandidateRepository."""
    return PostgresRelationshipCandidateRepository(session=session)


async def get_mention_relationship_repository(session: SessionDep) -> PostgresMentionRelationshipRepository:
    """Dependency injector for PostgresMentionRelationshipRepository."""
    return PostgresMentionRelationshipRepository(session=session)


async def get_name_suggestion_repository(session: SessionDep) -> PostgresNameSuggestionRepository:
    """Dependency injector for PostgresNameSuggestionRepository."""
    return PostgresNameSuggestionRepository(session=session)


async def get_entity_match_repository(session: SessionDep) -> PostgresEntityMatchRepository:
    """Dependency injector for PostgresEntityMatchRepository."""
    return PostgresEntityMatchRepository(session=session)


async def get_event_repository(session: SessionDep) -> PostgresEventRepository:
    """Dependency injector for PostgresEventRepository."""
    return PostgresEventRepository(session=session)


async def get_tag_repository(session: SessionDep) -> PostgresTagRepository:
    """Dependency injector for PostgresTagRepository."""
    return PostgresTagRepository(session=session)


async def get_table_mapping_repository(session: SessionDep) -> PostgresTableMappingRepository:
    """Dependency injector for PostgresTableMappingRepository."""
    return PostgresTableMappingRepository(session=session)


async def get_identity_document_repository(session: SessionDep) -> PostgresIdentityDocumentRepository:
    """Dependency injector for PostgresIdentityDocumentRepository."""
    return PostgresIdentityDocumentRepository(session=session)


async def get_translation_repository(session: SessionDep) -> PostgresTranslationRepository:
    """Dependency injector for PostgresTranslationRepository."""
    return PostgresTranslationRepository(session=session)


TranslationDatastoreDep = Annotated[PostgresTranslationRepository, Depends(get_translation_repository)]
DatasetDatastoreDep = Annotated[PostgresDatasetRepository, Depends(get_dataset_repository)]
EnrichmentDatastoreDep = Annotated[PostgresEnrichmentRepository, Depends(get_enrichment_repository)]
EnrichmentRunDatastoreDep = Annotated[PostgresEnrichmentRunRepository, Depends(get_enrichment_run_repository)]
FileDatastoreDep = Annotated[PostgresFileRepository, Depends(get_file_repository)]
ExtractedTextDatastoreDep = Annotated[PostgresExtractedTextRepository, Depends(get_extracted_text_repository)]
ImageDatastoreDep = Annotated[PostgresImageRepository, Depends(get_image_repository)]
SearchRecordDatastoreDep = Annotated[PostgresSearchRecordRepository, Depends(get_search_record_repository)]
DatasetProfileDatastoreDep = Annotated[PostgresDatasetProfileRepository, Depends(get_dataset_profile_repository)]
UserDatastoreDep = Annotated[PostgresUserRepository, Depends(get_user_repository)]
DatabaseMetricsDatastoreDep = Annotated[PostgresDatabaseMetricsRepository, Depends(get_database_metrics_repository)]
FaceDatastoreDep = Annotated[PostgresFaceRepository, Depends(get_face_repository)]
PersonDatastoreDep = Annotated[PostgresPersonRepository, Depends(get_person_repository)]
CommentDatastoreDep = Annotated[PostgresCommentRepository, Depends(get_comment_repository)]
FaceMatchDatastoreDep = Annotated[PostgresFaceMatchRepository, Depends(get_face_match_repository)]
EntityDatastoreDep = Annotated[PostgresEntityRepository, Depends(get_entity_repository)]
MentionDatastoreDep = Annotated[PostgresMentionRepository, Depends(get_mention_repository)]
LocationDatastoreDep = Annotated[PostgresLocationRepository, Depends(get_location_repository)]
GraphDatastoreDep = Annotated[PostgresGraphRepository, Depends(get_graph_repository)]
GraphAnalyticsDatastoreDep = Annotated[PostgresGraphAnalyticsRepository, Depends(get_graph_analytics_repository)]
GroupDatastoreDep = Annotated[PostgresGroupRepository, Depends(get_group_repository)]
RelationshipCandidateDatastoreDep = Annotated[
    PostgresRelationshipCandidateRepository, Depends(get_relationship_candidate_repository)
]
MentionRelationshipDatastoreDep = Annotated[
    PostgresMentionRelationshipRepository, Depends(get_mention_relationship_repository)
]
NameSuggestionDatastoreDep = Annotated[PostgresNameSuggestionRepository, Depends(get_name_suggestion_repository)]
EntityMatchDatastoreDep = Annotated[PostgresEntityMatchRepository, Depends(get_entity_match_repository)]
EventDatastoreDep = Annotated[PostgresEventRepository, Depends(get_event_repository)]
TagDatastoreDep = Annotated[PostgresTagRepository, Depends(get_tag_repository)]
TableMappingDatastoreDep = Annotated[PostgresTableMappingRepository, Depends(get_table_mapping_repository)]
IdentityDocumentDatastoreDep = Annotated[PostgresIdentityDocumentRepository, Depends(get_identity_document_repository)]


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
    predicted_tags: Annotated[list[str] | None, Form(alias="predictedTags")] = None,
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
            "predicted_tags": predicted_tags,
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
    "User",
    "UserDatasetAccess",
    "Dataset",
    "File",
    "Image",
    "Enrichment",
    "Face",
    "FaceMatch",
    "Person",
    "Comment",
    "end_transactions",
    "get_dataset_repository",
    "get_enrichment_repository",
    "get_enrichment_run_repository",
    "get_file_repository",
    "get_extracted_text_repository",
    "get_image_repository",
    "get_face_repository",
    "get_person_repository",
    "get_comment_repository",
    "get_face_match_repository",
    "get_entity_repository",
    "get_mention_repository",
    "get_location_repository",
    "get_graph_repository",
    "get_relationship_candidate_repository",
    "get_entity_match_repository",
    "get_event_repository",
    "DatasetDatastoreDep",
    "EnrichmentDatastoreDep",
    "EnrichmentRunDatastoreDep",
    "FileDatastoreDep",
    "ExtractedTextDatastoreDep",
    "ImageDatastoreDep",
    "ImageSimilaritySearchFormParametersDep",
    "FaceDatastoreDep",
    "PersonDatastoreDep",
    "CommentDatastoreDep",
    "FaceMatchDatastoreDep",
    "EntityDatastoreDep",
    "MentionDatastoreDep",
    "LocationDatastoreDep",
    "GraphDatastoreDep",
    "GraphAnalyticsDatastoreDep",
    "RelationshipCandidateDatastoreDep",
    "MentionRelationshipDatastoreDep",
    "NameSuggestionDatastoreDep",
    "EntityMatchDatastoreDep",
    "EventDatastoreDep",
    "TagDatastoreDep",
    "TableMappingDatastoreDep",
    "TranslationDatastoreDep",
    "FaceSimilaritySearchFormParametersDep",
]
