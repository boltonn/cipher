"""Every Elasticsearch read-model index, defined apart from the repositories that query them.

Repositories import the indices they search from here, so one repository never imports another just
to reach its index.
"""

from typing import cast

from cipher.datastores.elasticsearch.read_model import (
    DATA_DATE,
    KEYWORD,
    NAME_ANALYZERS,
    NAME_FIELD,
    NOT_INDEXED,
    TEXT_ANALYZERS,
    TEXT_FIELD,
    IndexSpec,
    vector,
)
from cipher.datastores.postgres.tables.chunk import CHUNK_EMBEDDING_DIMENSION, COPY_ARRAY_COLUMNS
from cipher.datastores.postgres.tables.image import IMAGE_EMBEDDING_DIMENSION
from cipher.schemas.identity.face import FACE_EMBEDDING_DIMENSION

_LONG = {"type": "long"}

_LONG_KEYWORD = {"type": "keyword", "ignore_above": 8000}

_TAG_SCORES = {"type": "nested", "properties": {"tag": KEYWORD, "score": {"type": "double"}}}

CHUNKS = IndexSpec(
    name="chunks",
    analyzers=TEXT_ANALYZERS,
    properties={
        "text": TEXT_FIELD,
        "text_translated": TEXT_FIELD,
        "title": TEXT_FIELD,
        "embedding": vector(CHUNK_EMBEDDING_DIMENSION),
        "chunk_index": {"type": "integer"},
        "start_offset": {"type": "integer"},
        "end_offset": {"type": "integer"},
        "date_content": DATA_DATE,
        "date_content_min": DATA_DATE,
        "date_content_max": DATA_DATE,
        "attachments": NOT_INDEXED,
        "recipients": NOT_INDEXED,
        "sent_to": NOT_INDEXED,
        "cc": NOT_INDEXED,
        "bcc": NOT_INDEXED,
        "sent_from": NOT_INDEXED,
        "headers": NOT_INDEXED,
        "metadata": NOT_INDEXED,
        **{name: KEYWORD for name in ("entity_ids", "entity_types", "selector_types", "selector_subtypes")},
        **{
            name: KEYWORD
            for name in ("text_id", "sha256", "content_key", "dataset_ids", "filetype_groups", "filetypes", "tags")
        },
        **{name: KEYWORD for name in COPY_ARRAY_COLUMNS},
    },
)

COMMENTS = IndexSpec(
    name="comments",
    properties={
        "content": {"type": "text", "analyzer": "standard"},
        "search": {"properties": {"dataset_ids": KEYWORD}},
    },
)

DATASETS = IndexSpec(
    name="datasets",
    properties={
        "name": {"type": "keyword"},
        "description": {"type": "keyword", "ignore_above": 8000},
        "search": {
            "properties": {
                "file_count": _LONG,
                "total_size_bytes": _LONG,
                "filetype_count": _LONG,
                "member_count": _LONG,
            }
        },
    },
)

DATASET_PROFILES = IndexSpec(
    name="dataset-profiles", properties={"dataset_id": KEYWORD, "search": {"properties": {"profile": NOT_INDEXED}}}
)

EMAILS = IndexSpec(
    name="emails",
    properties={
        "search": {
            "properties": {
                "dataset_ids": KEYWORD,
                "dates": KEYWORD,
                "copies": {
                    "type": "nested",
                    "properties": {"date": KEYWORD, "year": KEYWORD, "month": KEYWORD, "day": KEYWORD},
                },
                "slots": {
                    "type": "nested",
                    "properties": {
                        "sender": {"type": "boolean"},
                        "recipient": {"type": "boolean"},
                        "entity_ids": KEYWORD,
                        "party_id": KEYWORD,
                        "address_id": KEYWORD,
                    },
                },
            }
        }
    },
)

ENTITIES = IndexSpec(
    name="entities",
    analyzers=NAME_ANALYZERS,
    properties={
        "display_name": NAME_FIELD,
        "aliases": NAME_FIELD,
        "notes": {"type": "text", "analyzer": "icu_analyzer"},
        "search": {
            "properties": {
                "name_key": KEYWORD,
                "dataset_ids": KEYWORD,
                "is_canonical": {"type": "boolean"},
                "selector_value": KEYWORD,
                "country": KEYWORD,
                "date_of_birth": {"type": "date"},
                "relationship_count": {"type": "integer"},
                "pending_match_count": {"type": "integer"},
                "detail": NOT_INDEXED,
                "evidence": {
                    "type": "nested",
                    "properties": {
                        "dataset_id": KEYWORD,
                        "source_tags": KEYWORD,
                        "mention_count": {"type": "integer"},
                        "file_count": {"type": "integer"},
                        "is_correspondent": {"type": "boolean"},
                        "extractors": KEYWORD,
                    },
                },
            }
        },
    },
)

ENTITY_MATCHES = IndexSpec(
    name="entity-matches",
    properties={
        "dataset_id": KEYWORD,
        "similarity_score": {"type": "float"},
        "mention_count": {"type": "integer"},
        "explanation": NOT_INDEXED,
        "search": {
            "properties": {
                "group_key": KEYWORD,
                "is_group": {"type": "boolean"},
                "entity_name": KEYWORD,
                "entity_type": KEYWORD,
                "entity_person_id": KEYWORD,
                "entity_is_canonical": {"type": "boolean"},
                "entity_pending_merge_count": {"type": "integer"},
            }
        },
    },
)

EVENTS = IndexSpec(
    name="events",
    properties={
        "title": _LONG_KEYWORD,
        "date_precision": KEYWORD,
        "summary": {"type": "text", "index": False},
        "notes": {"type": "text", "index": False},
        "details": NOT_INDEXED,
        "confidence": {"type": "double"},
        "search": {
            "properties": {
                "title_lower": _LONG_KEYWORD,
                "event_type_name": KEYWORD,
                "status_name": KEYWORD,
                "month": KEYWORD,
                "dataset_ids": KEYWORD,
                "participants": {
                    "type": "nested",
                    "properties": {
                        "entity_id": KEYWORD,
                        "entity_name": _LONG_KEYWORD,
                        "raw_name": _LONG_KEYWORD,
                        "raw_email": _LONG_KEYWORD,
                        "raw": _LONG_KEYWORD,
                        "raw_key": _LONG_KEYWORD,
                    },
                },
                "places": {
                    "type": "nested",
                    "properties": {
                        "location_id": KEYWORD,
                        "location_name": _LONG_KEYWORD,
                        "location_label": _LONG_KEYWORD,
                        "raw_text": _LONG_KEYWORD,
                        "raw_key": _LONG_KEYWORD,
                    },
                },
                "participant_rows": NOT_INDEXED,
                "place_rows": NOT_INDEXED,
            }
        },
    },
)

TEXTS = IndexSpec(
    name="texts",
    properties={
        "content": {"type": "text", "index": False},
        "metadata": NOT_INDEXED,
        "corrected_ranges": NOT_INDEXED,
        "prechunked": NOT_INDEXED,
        "search": {
            "properties": {
                "dataset_id": KEYWORD,
                "text_id": KEYWORD,
                "date_created": DATA_DATE,
                "display_name": NOT_INDEXED,
                "date_content": NOT_INDEXED,
                "filetype_group": KEYWORD,
                "meaningful_hash": KEYWORD,
                "conversation_id": KEYWORD,
                "message_key": KEYWORD,
                "title_lower": {"type": "keyword", "ignore_above": 8000},
                "sender": KEYWORD,
                "date_sent": DATA_DATE,
                "title": NOT_INDEXED,
                "from_name": NOT_INDEXED,
                "from_address": NOT_INDEXED,
            }
        },
    },
)

FACES = IndexSpec(
    name="faces",
    properties={
        "landmarks": NOT_INDEXED,
        "pose": NOT_INDEXED,
        "bounding_box": NOT_INDEXED,
        "search": {
            "properties": {
                "embedding": vector(FACE_EMBEDDING_DIMENSION, similarity="max_inner_product"),
                "dataset_ids": KEYWORD,
                "pending_person_ids": KEYWORD,
                "min_size": {"type": "double"},
                "listed": NOT_INDEXED,
                "is_listed": {"type": "boolean"},
                "uri": NOT_INDEXED,
            }
        },
    },
)

FACE_MATCHES = IndexSpec(name="face-matches", properties={"similarity_score": {"type": "double"}})

FILES = IndexSpec(
    name="files",
    properties={
        "dataset_id": KEYWORD,
        "path": KEYWORD,
        "filename": KEYWORD,
        "text_id": KEYWORD,
        "uri": {"type": "keyword", "index": False},
        "compression": NOT_INDEXED,
        "tag_scores": NOT_INDEXED,
        "search": {
            "properties": {
                "folder": KEYWORD,
                "ancestors": KEYWORD,
                "has_text": {"type": "boolean"},
                "member_count": {"type": "integer"},
                "filetype_lower": KEYWORD,
                "date_created_us": _LONG,
                "table_sheets": NOT_INDEXED,
                "has_table_sheets": {"type": "boolean"},
                "date_loaded": {"type": "date_nanos"},
            }
        },
    },
    settings={"max_result_window": 1_000_000},
)

RELATIONSHIPS = IndexSpec(
    name="relationships",
    properties={
        "src_entity_id": KEYWORD,
        "dst_entity_id": KEYWORD,
        "relationship_type": KEYWORD,
        "weight": {"type": "float"},
        "attributes": NOT_INDEXED,
        "search": {"properties": {"endpoints": KEYWORD, "dataset_ids": KEYWORD}},
    },
)

IMAGES = IndexSpec(
    name="images",
    properties={
        "tag_scores": NOT_INDEXED,
        "search": {
            "properties": {
                "embedding": vector(IMAGE_EMBEDDING_DIMENSION, similarity="max_inner_product"),
                "file_ids": KEYWORD,
                "dataset_ids": KEYWORD,
                "files": {"type": "nested", "properties": {"dataset_id": KEYWORD, "filetype": KEYWORD}},
                "predictions": _TAG_SCORES,
                "scores": _TAG_SCORES,
                "month": KEYWORD,
                "uri": NOT_INDEXED,
            }
        },
    },
)

LOCATIONS = IndexSpec(
    name="locations",
    properties={
        "geo_json": NOT_INDEXED,
        "attributes": NOT_INDEXED,
        "sequence": {"type": "integer"},
        "search": {
            "properties": {
                "shape": {"type": "geo_shape", "ignore_malformed": True},
                "is_observed": {"type": "boolean"},
                "dataset_ids": KEYWORD,
            }
        },
    },
)

MENTIONS = IndexSpec(
    name="mentions",
    analyzers=TEXT_ANALYZERS,
    properties={
        "surface_text": {
            **TEXT_FIELD,
            "fields": {**cast(dict, TEXT_FIELD["fields"]), "keyword": {"type": "keyword", "ignore_above": 1024}},
        },
        "context": TEXT_FIELD,
        "attributes": {"type": "object", "enabled": False},
        "bounding_box": {"type": "object", "enabled": False},
        "dataset_ids": KEYWORD,
        "search": {
            "properties": {
                "source_tags": KEYWORD,
                "is_header": {"type": "boolean"},
                "group_key": KEYWORD,
                "context_key": {"type": "keyword", "ignore_above": 512},
                "source": KEYWORD,
                "copy_file_id": KEYWORD,
                "copies": {"type": "keyword", "index": False, "doc_values": False},
            }
        },
    },
)

NAME_GROUPS = IndexSpec(
    name="name-groups",
    properties={
        "dataset_id": KEYWORD,
        "normalized_value": KEYWORD,
        "is_ambiguous": {"type": "boolean"},
        "mention_count": {"type": "integer"},
        "extractors": KEYWORD,
        "search": {
            "properties": {
                "evidence": {
                    "type": "nested",
                    "properties": {
                        "source_tags": KEYWORD,
                        "mention_count": {"type": "integer"},
                        "file_count": {"type": "integer"},
                        "is_correspondent": {"type": "boolean"},
                        "surface": {"type": "keyword", "index": False},
                        "sample_context": {"type": "keyword", "index": False},
                        "sample_surface": {"type": "keyword", "index": False},
                    },
                }
            }
        },
    },
)

MENTION_RELATIONSHIPS = IndexSpec(
    name="mention-relationships",
    properties={
        "confidence": {"type": "double"},
        "attributes": NOT_INDEXED,
        "context": {"type": "keyword", "index": False},
        "search": {
            "properties": {
                "src": NOT_INDEXED,
                "dst": NOT_INDEXED,
                "src_entity_id": KEYWORD,
                "dst_entity_id": KEYWORD,
                "src_file_id": KEYWORD,
                "src_entity_type": KEYWORD,
                "copy_file_id": KEYWORD,
                "copy_dataset_id": KEYWORD,
            }
        },
        "dataset_ids": KEYWORD,
        "text_id": KEYWORD,
    },
)

EMAIL_SIGNATURES = IndexSpec(
    name="email-signatures",
    properties={
        "dataset_id": KEYWORD,
        "search": {
            "properties": {
                "text": {"type": "keyword", "ignore_above": 8000},
                "date_sent": DATA_DATE,
                "summary": NOT_INDEXED,
            }
        },
    },
)

PERSONS = IndexSpec(
    name="persons",
    properties={
        "search": {
            "properties": {
                "is_named": {"type": "boolean"},
                "is_provisional": {"type": "boolean"},
                "face_count": {"type": "integer"},
                "dataset_ids": KEYWORD,
            }
        },
    },
)

RELATIONSHIP_CANDIDATES = IndexSpec(
    name="relationship-candidates",
    properties={
        "dataset_id": KEYWORD,
        "confidence": {"type": "double"},
        "attributes": NOT_INDEXED,
        "search": {"properties": {"endpoints": KEYWORD}},
    },
)

SEARCH_RECORDS = IndexSpec(
    name="search-records",
    properties={"filters": NOT_INDEXED, "search": {"properties": {"llm_plan": NOT_INDEXED}}},
)

TABLE_MAPPINGS = IndexSpec(
    name="table-mappings",
    properties={
        "dataset_id": KEYWORD,
        "mapping": NOT_INDEXED,
        "sample": NOT_INDEXED,
        "search": {"properties": {"files": NOT_INDEXED, "summary": NOT_INDEXED}},
    },
)

TAGS = IndexSpec(
    name="tags",
    properties={
        "score": {"type": "double"},
        "search": {"properties": {"user_name": KEYWORD, "date_updated_us": {"type": "long"}}},
    },
)

USERS = IndexSpec(
    name="users",
    properties={"search": {"properties": {"dataset_ids": KEYWORD, "selected_dataset_ids": KEYWORD}}},
)
