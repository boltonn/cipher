# isort: skip_file
from __future__ import annotations

# Import all models that have 'table=True'
##### WARNING: CAREFUL WHEN EDITING #####
##### ORDER OF IMPORTS MATTERS FOR TABLE DEPENDENCIES #####
from cipher.datastores.postgres.tables.file import FileTable
from cipher.datastores.postgres.tables.dataset import DatasetTable
from cipher.datastores.postgres.tables.enrichment import EnrichmentTable
from cipher.datastores.postgres.tables.enrichment_run import EnrichmentRunTable
from cipher.datastores.postgres.tables.image import ImageTable
from cipher.datastores.postgres.tables.extracted_text import ExtractedTextTable
from cipher.datastores.postgres.tables.chunk import ChunkTable
from cipher.datastores.postgres.tables.contact import ContactTable
from cipher.datastores.postgres.tables.user import UserTable
from cipher.datastores.postgres.tables.person import PersonTable
from cipher.datastores.postgres.tables.emblem import EmblemTable
from cipher.datastores.postgres.tables.emblem_match import EmblemMatchTable
from cipher.datastores.postgres.tables.face import FaceTable
from cipher.datastores.postgres.tables.face_match import FaceMatchTable
from cipher.datastores.postgres.tables.location import LocationTable
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_name_key import EntityNameKeyTable
from cipher.datastores.postgres.tables.group import GroupTable
from cipher.datastores.postgres.tables.organization import OrganizationTable
from cipher.datastores.postgres.tables.vehicle import VehicleTable
from cipher.datastores.postgres.tables.selector import SelectorTable
from cipher.datastores.postgres.tables.mention import MentionTable
from cipher.datastores.postgres.tables.mention_relationship import MentionRelationshipTable
from cipher.datastores.postgres.tables.entity_evidence import EntityEvidenceTable
from cipher.datastores.postgres.tables.entity_graph_metric import EntityGraphMetricTable
from cipher.datastores.postgres.tables.name_group import NameGroupTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.entity_relationship_candidate import (
    EntityRelationshipCandidateTable,
)
from cipher.datastores.postgres.tables.entity_match import EntityMatchTable
from cipher.datastores.postgres.tables.event import EventTable
from cipher.datastores.postgres.tables.event_participant import EventParticipantTable
from cipher.datastores.postgres.tables.event_place import EventPlaceTable
from cipher.datastores.postgres.tables.tag import TagDefinitionTable, TagTable
from cipher.datastores.postgres.tables.comment import CommentTable
from cipher.datastores.postgres.tables.dataset_profile import DatasetProfileTable
from cipher.datastores.postgres.tables.search import SearchTable
from cipher.datastores.postgres.tables.identity_document import IdentityDocumentTable
from cipher.datastores.postgres.tables.table_mapping import TableMappingTable
from cipher.datastores.postgres.tables.translation import TranslationTable

__all__ = [
    "EmblemMatchTable",
    "EmblemTable",
    "FileTable",
    "DatasetTable",
    "EnrichmentTable",
    "EnrichmentRunTable",
    "ImageTable",
    "ExtractedTextTable",
    "ChunkTable",
    "ContactTable",
    "UserTable",
    "PersonTable",
    "FaceTable",
    "FaceMatchTable",
    "EntityTable",
    "EntityNameKeyTable",
    "GroupTable",
    "OrganizationTable",
    "VehicleTable",
    "LocationTable",
    "SelectorTable",
    "MentionTable",
    "EntityEvidenceTable",
    "EntityGraphMetricTable",
    "NameGroupTable",
    "MentionRelationshipTable",
    "EntityRelationshipTable",
    "EntityRelationshipCandidateTable",
    "EntityMatchTable",
    "EventTable",
    "EventParticipantTable",
    "EventPlaceTable",
    "TagTable",
    "TagDefinitionTable",
    "CommentTable",
    "DatasetProfileTable",
    "SearchTable",
    "TableMappingTable",
    "IdentityDocumentTable",
    "TranslationTable",
]
