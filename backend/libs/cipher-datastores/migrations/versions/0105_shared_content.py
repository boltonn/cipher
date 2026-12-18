"""Shared content: texts, chunks and mentions stored once, with `dataset_ids` deciding who sees them.

Schema only (docs/proposals/shared-content.md §10): `extracted_text`, `chunk`, `mention`,
`mention_relationship` and what is derived from them (matches, relationship candidates, name groups,
entity evidence) are emptied, not converted; re-run the text steps. Images, faces and identity
documents keep their rows and get `dataset_ids` from the files holding their bytes.

Revision ID: 0105_shared_content
Revises: 0104_group_kinds
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from cipher.datastores.postgres.tables.access import (
    RESTRICTED_EVIDENCE_FUNCTION,
    TRIGGER_FUNCTIONS,
    VISIBILITY,
    policy_sql,
)
from cipher.datastores.postgres.tables.changes import (
    ENTITY_EVIDENCE_STALE_FUNCTIONS,
    NAME_GROUP_STALE_FUNCTIONS,
    PARENT_TOUCHES,
    TOUCH_NAME_GROUP_FUNCTION,
    parent_touch_sql,
)

revision: str = "0105_shared_content"
down_revision: str | None = "0104_group_kinds"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_EMPTIED = (
    "entity_match",
    "entity_relationship_candidate",
    "mention_relationship",
    "mention",
    "chunk",
    "extracted_text",
    "name_group",
    "entity_evidence",
)
_POLICY_TABLES = (
    "file",
    "extracted_text",
    "chunk",
    "image",
    "face",
    "identity_document",
    "mention",
    "mention_relationship",
)


def _dataset_ids() -> sa.Column:
    return sa.Column("dataset_ids", ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'"))


def _gin(table: str) -> None:
    op.create_index(f"ix_{table}_dataset_ids", table, ["dataset_ids"], postgresql_using="gin")


def upgrade() -> None:
    """Empty the text-level tables, re-key them on the text, and add `dataset_ids` to shared content."""
    op.execute(f"TRUNCATE {', '.join(_EMPTIED)}")
    # The old policies read `dataset_id`; they're recreated on `dataset_ids` below.
    for table in ("mention", "mention_relationship", "identity_document"):
        for policy in ("cipher_read", "cipher_insert", "cipher_update", "cipher_delete"):
            op.execute(f'DROP POLICY IF EXISTS {policy} ON "{table}"')

    op.add_column("file", sa.Column("metadata", JSONB, nullable=True))
    op.add_column("file", sa.Column("text_id", sa.String, nullable=True))
    op.create_index("ix_file_text_id", "file", ["text_id"])
    for key in ("meaningful_hash", "conversation_id", "message_id"):
        op.execute(f"DROP INDEX IF EXISTS ix_extracted_text_{key}")
        op.execute(f"CREATE INDEX ix_file_{key} ON file ((metadata->>'{key}')) WHERE metadata ? '{key}'")

    op.drop_column("extracted_text", "file_id")
    op.add_column("extracted_text", _dataset_ids())
    _gin("extracted_text")
    op.add_column("extracted_text", sa.Column("language", sa.String, nullable=True))
    op.add_column("extracted_text", sa.Column("page_count", sa.Integer, nullable=True))
    op.add_column("extracted_text", sa.Column("image_pages", ARRAY(sa.Integer), nullable=True))
    op.add_column("extracted_text", sa.Column("ocr_pages", ARRAY(sa.Integer), nullable=True))
    op.add_column("extracted_text", sa.Column("ocr_model", sa.String, nullable=True))
    op.create_index("ix_extracted_text_language", "extracted_text", ["language"])
    op.create_foreign_key("file_text_id_fkey", "file", "extracted_text", ["text_id"], ["id"], ondelete="SET NULL")

    for column in ("dataset_id", "file_id", "sha256", "filetype_group", "duplicate_file_ids"):
        op.drop_column("chunk", column)
    op.add_column("chunk", sa.Column("text_id", sa.String, nullable=False))
    op.create_foreign_key("chunk_text_id_fkey", "chunk", "extracted_text", ["text_id"], ["id"], ondelete="CASCADE")
    op.add_column("chunk", _dataset_ids())
    op.add_column(
        "chunk", sa.Column("filetype_groups", ARRAY(sa.String), nullable=False, server_default=sa.text("'{}'"))
    )
    op.create_index("ix_chunk_text_id", "chunk", ["text_id"])
    op.create_index("ix_chunk_text_offset", "chunk", ["text_id", "start_offset"])
    _gin("chunk")
    op.create_index("ix_chunk_filetype_groups", "chunk", ["filetype_groups"], postgresql_using="gin")
    op.execute("CREATE INDEX ix_chunk_date_content ON chunk (date_content DESC NULLS LAST)")
    op.add_column("chunk", sa.Column("date_content_min", sa.DateTime(timezone=True), nullable=True))
    op.add_column("chunk", sa.Column("date_content_max", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_chunk_date_content_range", "chunk", ["date_content_min", "date_content_max"])
    for column in (
        "sender_addresses",
        "recipient_addresses",
        "source_tags",
        "message_states",
        "source_tags_all",
        "message_states_all",
    ):
        op.add_column("chunk", sa.Column(column, ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'")))
        op.create_index(f"ix_chunk_{column}", "chunk", [column], postgresql_using="gin")
    op.execute("CREATE INDEX ix_chunk_summary_text ON chunk (text_id) WHERE is_summary")

    op.drop_column("mention", "dataset_id")
    op.add_column("mention", _dataset_ids())
    _gin("mention")
    op.create_index("ix_mention_entity", "mention", ["entity_id"])
    op.create_index("ix_mention_value", "mention", ["normalized_value"])
    op.execute("CREATE INDEX ix_mention_unresolved ON mention USING gin (dataset_ids) WHERE entity_id IS NULL")

    op.drop_column("mention_relationship", "dataset_id")
    op.add_column("mention_relationship", _dataset_ids())
    op.add_column("mention_relationship", sa.Column("text_id", sa.String, nullable=True))
    op.create_foreign_key(
        "mention_relationship_text_id_fkey",
        "mention_relationship",
        "extracted_text",
        ["text_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_mention_relationship_text_id", "mention_relationship", ["text_id"])
    _gin("mention_relationship")

    for table in ("image", "face", "identity_document"):
        op.add_column(table, _dataset_ids())
        _gin(table)
    op.execute(
        "UPDATE image i SET dataset_ids = array(SELECT DISTINCT f.dataset_id::text FROM file f "
        "WHERE f.sha256 = i.id ORDER BY 1)"
    )
    op.execute("UPDATE face x SET dataset_ids = i.dataset_ids FROM image i WHERE i.id = x.image_id")
    # One reading per image page: keep the corrected (or else oldest) row of each.
    op.execute(
        "DELETE FROM identity_document d USING identity_document k "
        "WHERE d.sha256 = k.sha256 AND d.page_number = k.page_number AND d.id <> k.id "
        "AND (d.is_corrected, k.date_created, k.id) < (k.is_corrected, d.date_created, d.id)"
    )
    op.execute(
        "UPDATE identity_document x SET dataset_ids = array(SELECT DISTINCT f.dataset_id::text FROM file f "
        "WHERE f.sha256 = x.sha256 ORDER BY 1)"
    )
    op.drop_constraint("uq_identity_document_dataset_image", "identity_document")
    op.drop_column("identity_document", "dataset_id")
    op.create_unique_constraint("uq_identity_document_image", "identity_document", ["sha256", "page_number"])

    for statement in [
        *TRIGGER_FUNCTIONS,
        RESTRICTED_EVIDENCE_FUNCTION,
        TOUCH_NAME_GROUP_FUNCTION,
        *NAME_GROUP_STALE_FUNCTIONS,
        *ENTITY_EVIDENCE_STALE_FUNCTIONS,
    ]:
        op.execute(statement)
    for table in _POLICY_TABLES:
        visible, check_insert = VISIBILITY[table]
        for statement in policy_sql(table, visible, check_insert=check_insert):
            op.execute(statement)
    op.execute("DROP TRIGGER IF EXISTS cipher_touch_file_by_file_id ON chunk")
    op.execute("DROP TRIGGER IF EXISTS cipher_touch_extracted_text_by_file_id ON mention_relationship")
    for touch in PARENT_TOUCHES:
        if (touch.child, touch.column) in {("chunk", "text_id"), ("mention_relationship", "text_id")}:
            for statement in parent_touch_sql(touch):
                op.execute(statement)


def downgrade() -> None:
    """Not reversible: the per-file rows were emptied, not converted."""
    raise NotImplementedError("0105_shared_content is one-way; restore from a backup")
