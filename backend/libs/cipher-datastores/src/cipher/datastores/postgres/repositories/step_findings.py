"""What an analytic has found in a dataset: a few counts, taken once when it completes."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.schemas.graph.ontology import EntityType, SelectorType
from cipher.schemas.ingestion.enrichment import RESOLUTION_RUN, EnrichmentType
from cipher.schemas.ingestion.run_plan import FindingKind, StepFinding

_FILES_READ = """
    SELECT f.id, f.text_id FROM file f JOIN enrichment e ON e.enrichable_id = f.id
    WHERE f.dataset_id = :dataset_id AND e.enrichment_type = '{step}' AND e.status = 'COMPLETED'
"""
"""The files an analytic got through."""

_COUNT_READ = """
    (SELECT count(*) FROM enrichment WHERE dataset_id = :dataset_id AND enrichment_type = '{step}'
       AND status = 'COMPLETED')
"""

# `octet_length` is known without unpacking the text, so this stays quick on large datasets.
_WITH_TEXT = f"""
SELECT 'files_with_text', count(*) FILTER (WHERE octet_length(t.content) > 0), count(*)
FROM ({_FILES_READ}) read LEFT JOIN extracted_text t ON t.id = read.text_id
"""


def _names(entity_type: EntityType, kind: FindingKind) -> str:
    return f"""
    SELECT '{kind.value}', count(DISTINCT normalized_value), NULL FROM mention
    WHERE dataset_ids @> ARRAY[:dataset_id] AND entity_type = '{entity_type.name}' AND selector_type IS NULL"""


def _entities(entity_type: EntityType, kind: FindingKind) -> str:
    return f"""
    SELECT '{kind.value}', count(*), NULL FROM entity
    WHERE dataset_ids @> ARRAY[:dataset_id] AND entity_type = '{entity_type.name}'"""


def _all(*queries: str) -> str:
    return " UNION ALL ".join(queries)


_QUERIES: dict[str, str] = {
    EnrichmentType.TEXT_EXTRACTION.value: _all(
        _WITH_TEXT.format(step="TEXT_EXTRACTION"),
        f"""SELECT 'scanned_files', count(*), NULL FROM ({_FILES_READ.format(step="TEXT_EXTRACTION")}) read
        JOIN extracted_text t ON t.id = read.text_id WHERE cardinality(t.image_pages) > 0""",
        "SELECT 'attachments', count(*), NULL FROM file WHERE dataset_id = :dataset_id AND is_attachment",
    ),
    EnrichmentType.OCR.value: _WITH_TEXT.format(step="OCR"),
    EnrichmentType.IMAGE_EXTRACTION.value: f"""
        WITH found AS (
            SELECT f.parent_id FROM file f JOIN file p ON p.id = f.parent_id
            WHERE f.dataset_id = :dataset_id AND f.filetype_group = 'image' AND p.filetype_group = 'document')
        SELECT 'images', count(*), NULL FROM found
        UNION ALL SELECT 'documents_with_images', count(DISTINCT parent_id),
            {_COUNT_READ.format(step="IMAGE_EXTRACTION")} FROM found""",
    EnrichmentType.IMAGE_EMBEDDING.value: """
        WITH embedded AS (
            SELECT tag_scores FROM image WHERE dataset_ids @> ARRAY[:dataset_id] AND embedding IS NOT NULL)
        SELECT 'images', count(*), NULL FROM embedded
        UNION ALL SELECT 'images_with_text', count(*), NULL FROM embedded WHERE (tag_scores ->> 'has_text')::float >= 0.5
        UNION ALL SELECT 'images_like_ids', count(*), NULL FROM embedded
            WHERE (tag_scores ->> 'identity_document')::float >= 0.5
        UNION ALL SELECT 'images_like_emblems', count(*), NULL FROM embedded
            WHERE (tag_scores ->> 'emblem')::float >= 0.5""",
    EnrichmentType.TEXT_EMBEDDING.value: """
        SELECT 'passages', count(*), NULL FROM chunk WHERE dataset_ids @> ARRAY[:dataset_id] AND NOT is_summary""",
    EnrichmentType.LANGUAGE_DETECTION.value: """
        WITH detected AS (
            SELECT t.language FROM file f JOIN extracted_text t ON t.id = f.text_id
            WHERE f.dataset_id = :dataset_id AND t.language IS NOT NULL)
        SELECT 'languages', count(DISTINCT language), NULL FROM detected
        UNION ALL SELECT 'files_not_in_english', count(*) FILTER (WHERE language <> 'en'), count(*) FROM detected""",
    EnrichmentType.TABLE_EXTRACTION.value: """
        SELECT 'table_layouts', count(*), NULL FROM table_mapping WHERE dataset_id = :dataset_id
        UNION ALL SELECT 'to_review', count(*), NULL FROM table_mapping
            WHERE dataset_id = :dataset_id AND NOT is_verified""",
    EnrichmentType.CONTACT_EXTRACTION.value: """
        SELECT 'contacts', count(*), NULL FROM contact c JOIN file f ON f.id = c.file_id
        WHERE f.dataset_id = :dataset_id""",
    EnrichmentType.SELECTOR_EXTRACTION.value: f"""
        WITH found AS (
            SELECT DISTINCT selector_type, normalized_value FROM mention
            WHERE dataset_ids @> ARRAY[:dataset_id] AND selector_type IS NOT NULL)
        SELECT 'email_addresses', count(*) FILTER (WHERE selector_type = '{SelectorType.EMAIL.name}'), NULL FROM found
        UNION ALL SELECT 'phone_numbers', count(*) FILTER (WHERE selector_type = '{SelectorType.PHONE.name}'), NULL
            FROM found
        UNION ALL SELECT 'other_selectors',
            count(*) FILTER (WHERE selector_type NOT IN ('{SelectorType.EMAIL.name}', '{SelectorType.PHONE.name}')), NULL
            FROM found""",
    EnrichmentType.ENTITY_EXTRACTION.value: _all(
        _names(EntityType.PERSON, FindingKind.PERSON_NAMES),
        _names(EntityType.ORGANIZATION, FindingKind.ORGANIZATION_NAMES),
        _names(EntityType.LOCATION, FindingKind.PLACE_NAMES),
    ),
    EnrichmentType.RELATIONSHIP_EXTRACTION.value: """
        SELECT 'email_links', count(*), NULL FROM entity_relationship
        WHERE dataset_ids @> ARRAY[:dataset_id] AND relationship_type = 'EMAILED'""",
    EnrichmentType.SIGNATURE_EXTRACTION.value: f"""
        SELECT 'emails_with_signature', count(DISTINCT file_id), {_COUNT_READ.format(step="SIGNATURE_EXTRACTION")}
        FROM mention WHERE dataset_ids @> ARRAY[:dataset_id] AND extractor = 'signature'""",
    EnrichmentType.EVENT_EXTRACTION.value: """
        SELECT 'events', count(*), NULL FROM event WHERE dataset_ids @> ARRAY[:dataset_id]""",
    EnrichmentType.EXIF_LOCATION.value: f"""
        SELECT 'photos_with_location', count(DISTINCT l.file_id), {_COUNT_READ.format(step="EXIF_LOCATION")}
        FROM location l JOIN file f ON f.id = l.file_id WHERE f.dataset_id = :dataset_id AND l.source = 'EXIF'""",
    EnrichmentType.FACE_DETECTION.value: f"""
        WITH found AS (
            SELECT image_id FROM face WHERE dataset_ids @> ARRAY[:dataset_id] AND date_rejected IS NULL)
        SELECT 'faces', count(*), NULL FROM found
        UNION ALL SELECT 'images_with_faces', count(DISTINCT image_id), {_COUNT_READ.format(step="FACE_DETECTION")}
            FROM found""",
    EnrichmentType.FACE_MATCHING.value: """
        WITH found AS (
            SELECT DISTINCT m.face_id, m.person_id FROM face_match m JOIN face f ON f.id = m.face_id
            WHERE f.dataset_ids @> ARRAY[:dataset_id] AND m.status = 'PENDING')
        SELECT 'faces_with_suggestion', count(DISTINCT face_id),
            (SELECT count(*) FROM face WHERE dataset_ids @> ARRAY[:dataset_id] AND date_rejected IS NULL) FROM found
        UNION ALL SELECT 'known_people', count(DISTINCT person_id), NULL FROM found""",
    EnrichmentType.FACE_CLUSTERING.value: """
        WITH found AS (
            SELECT person_id, assignment_method FROM face
            WHERE dataset_ids @> ARRAY[:dataset_id] AND date_rejected IS NULL)
        SELECT 'grouped_people', count(DISTINCT person_id) FILTER (WHERE assignment_method = 'AUTOMATIC'), NULL FROM found
        UNION ALL SELECT 'faces_grouped', count(*) FILTER (WHERE assignment_method = 'AUTOMATIC'), count(*) FROM found""",
    EnrichmentType.PLATE_DETECTION.value: f"""
        SELECT 'plates', count(DISTINCT normalized_value), NULL FROM mention
        WHERE dataset_ids @> ARRAY[:dataset_id] AND selector_type = '{SelectorType.LICENSE_PLATE.name}'""",
    EnrichmentType.IDENTITY_DOCUMENT.value: """
        WITH found AS (
            SELECT is_mrz_valid FROM identity_document
            WHERE dataset_ids @> ARRAY[:dataset_id] AND date_rejected IS NULL)
        SELECT 'identity_documents', count(*), NULL FROM found
        UNION ALL SELECT 'identity_documents_verified', count(*) FILTER (WHERE is_mrz_valid),
            count(is_mrz_valid) FROM found""",
    EnrichmentType.EMBLEM_DETECTION.value: """
        SELECT 'emblems', count(*), NULL FROM emblem WHERE dataset_ids @> ARRAY[:dataset_id] AND date_rejected IS NULL""",
    EnrichmentType.EMBLEM_MATCHING.value: """
        WITH found AS (
            SELECT DISTINCT m.emblem_id, m.entity_id FROM emblem_match m JOIN emblem e ON e.id = m.emblem_id
            WHERE e.dataset_ids @> ARRAY[:dataset_id] AND e.date_rejected IS NULL AND m.status = 'PENDING')
        SELECT 'emblems_with_suggestion', count(DISTINCT emblem_id),
            (SELECT count(*) FROM emblem WHERE dataset_ids @> ARRAY[:dataset_id] AND date_rejected IS NULL) FROM found
        UNION ALL SELECT 'suggested_owners', count(DISTINCT entity_id), NULL FROM found""",
    EnrichmentType.TEXT_SUMMARIZATION.value: """
        SELECT 'summaries', count(*), NULL FROM chunk WHERE dataset_ids @> ARRAY[:dataset_id] AND is_summary""",
    EnrichmentType.TRANSLATION.value: """
        SELECT 'translations', count(*), NULL FROM translation
        WHERE dataset_ids @> ARRAY[CAST(:dataset_id AS varchar)]""",
    RESOLUTION_RUN: _all(
        _entities(EntityType.PERSON, FindingKind.PEOPLE),
        _entities(EntityType.ORGANIZATION, FindingKind.ORGANIZATIONS),
        _entities(EntityType.LOCATION, FindingKind.PLACES),
    ),
}


async def step_findings(session: AsyncSession, *, step_type: str, dataset_id: str) -> list[StepFinding] | None:
    """What a step has found in a dataset up to now, the most telling first; None for a step that finds nothing itself."""
    query = _QUERIES.get(step_type)
    if query is None:
        return None
    rows = await session.execute(text(query), {"dataset_id": dataset_id})
    return [StepFinding(kind=FindingKind(kind), count=count, total=total) for kind, count, total in rows]
