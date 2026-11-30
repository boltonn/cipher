"""Every read-model index `cipher sync-search` keeps in step with Postgres, by index name."""

from cipher.datastores.elasticsearch.repositories.chunk_retrieval import CHUNK_PROJECTION
from cipher.datastores.elasticsearch.repositories.comment import COMMENT_PROJECTION
from cipher.datastores.elasticsearch.repositories.dataset import DATASET_PROJECTION
from cipher.datastores.elasticsearch.repositories.dataset_profile import DATASET_PROFILE_PROJECTION
from cipher.datastores.elasticsearch.repositories.emails import EMAIL_PROJECTION
from cipher.datastores.elasticsearch.repositories.entity import ENTITY_PROJECTION
from cipher.datastores.elasticsearch.repositories.entity_match import ENTITY_MATCH_PROJECTION
from cipher.datastores.elasticsearch.repositories.event import EVENT_PROJECTION
from cipher.datastores.elasticsearch.repositories.extracted_text import TEXT_PROJECTION
from cipher.datastores.elasticsearch.repositories.face import FACE_PROJECTION
from cipher.datastores.elasticsearch.repositories.face_match import FACE_MATCH_PROJECTION
from cipher.datastores.elasticsearch.repositories.file import FILE_PROJECTION
from cipher.datastores.elasticsearch.repositories.graph import RELATIONSHIP_PROJECTION
from cipher.datastores.elasticsearch.repositories.image import IMAGE_PROJECTION
from cipher.datastores.elasticsearch.repositories.location import LOCATION_PROJECTION
from cipher.datastores.elasticsearch.repositories.mention import MENTION_PROJECTION, NAME_GROUP_PROJECTION
from cipher.datastores.elasticsearch.repositories.mention_relationship import (
    EMAIL_SIGNATURE_PROJECTION,
    MENTION_RELATIONSHIP_PROJECTION,
)
from cipher.datastores.elasticsearch.repositories.person import PERSON_PROJECTION
from cipher.datastores.elasticsearch.repositories.relationship_candidate import RELATIONSHIP_CANDIDATE_PROJECTION
from cipher.datastores.elasticsearch.repositories.search_record import SEARCH_RECORD_PROJECTION
from cipher.datastores.elasticsearch.repositories.table_mapping import TABLE_MAPPING_PROJECTION
from cipher.datastores.elasticsearch.repositories.tag import TAG_PROJECTION
from cipher.datastores.elasticsearch.repositories.user import USER_PROJECTION
from cipher.datastores.elasticsearch.sync import Projection

PROJECTIONS: dict[str, Projection] = {
    projection.spec.name: projection
    for projection in (
        ENTITY_PROJECTION,
        MENTION_PROJECTION,
        NAME_GROUP_PROJECTION,
        EMAIL_PROJECTION,
        CHUNK_PROJECTION,
        ENTITY_MATCH_PROJECTION,
        RELATIONSHIP_PROJECTION,
        FILE_PROJECTION,
        TEXT_PROJECTION,
        IMAGE_PROJECTION,
        FACE_PROJECTION,
        FACE_MATCH_PROJECTION,
        PERSON_PROJECTION,
        RELATIONSHIP_CANDIDATE_PROJECTION,
        MENTION_RELATIONSHIP_PROJECTION,
        EMAIL_SIGNATURE_PROJECTION,
        EVENT_PROJECTION,
        LOCATION_PROJECTION,
        TABLE_MAPPING_PROJECTION,
        TAG_PROJECTION,
        COMMENT_PROJECTION,
        SEARCH_RECORD_PROJECTION,
        USER_PROJECTION,
        DATASET_PROJECTION,
        DATASET_PROFILE_PROJECTION,
    )
}
