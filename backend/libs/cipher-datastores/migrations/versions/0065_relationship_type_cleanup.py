"""Relationship type cleanup: drop `subsidiary_of` and `same_as`, narrow `owns`, comms between selectors only.

* `subsidiary_of` -> the org's `parent_id` (+ `category = 'subsidiary'`) and its `part_of` edge, when the
  org has no parent yet; otherwise dropped. Mention-level and candidate rows become `part_of`.
* `same_as` rows are deleted (duplicates are merged, never linked).
* `owns` -> a selector becomes `has_selector`; any other non org/location target is deleted.
* `emailed` / `called` / `messaged` / `paid` with a non-selector end are deleted (people roll up via `has_selector`).

Enum columns (`relationship_type`, `source`, `entity_type`) store member NAMES, so literals are upper case.

Revision ID: 0065_relationship_type_cleanup
Revises: 0064_relayed_sender_names
Create Date: 2026-11-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0065_relationship_type_cleanup"
down_revision: str | None = "0064_relayed_sender_names"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Rewrite or delete rows of the removed and narrowed relationship types."""
    op.execute(
        """
        WITH first_parent AS (
            SELECT DISTINCT ON (r.src_entity_id) r.src_entity_id, r.dst_entity_id
            FROM entity_relationship r
            JOIN organization o ON o.entity_id = r.src_entity_id AND o.parent_id IS NULL
            WHERE r.relationship_type = 'SUBSIDIARY_OF' AND r.src_entity_id <> r.dst_entity_id
            ORDER BY r.src_entity_id, r.date_created
        )
        UPDATE organization o
        SET parent_id = fp.dst_entity_id, category = COALESCE(o.category, 'subsidiary')
        FROM first_parent fp
        WHERE o.entity_id = fp.src_entity_id
        """
    )
    op.execute(
        """
        INSERT INTO entity_relationship (id, src_entity_id, dst_entity_id, relationship_type, directed, source,
                                         attributes, date_created, date_updated)
        SELECT gen_random_uuid()::text, o.entity_id, o.parent_id, 'PART_OF', true, 'MANUAL', '{}'::jsonb, now(), now()
        FROM organization o
        WHERE o.parent_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM entity_relationship r
                          WHERE r.src_entity_id = o.entity_id AND r.relationship_type = 'PART_OF')
        """
    )
    for table in ("mention_relationship", "entity_relationship_candidate"):
        src, dst = (
            ("src_mention_id", "dst_mention_id")
            if table == "mention_relationship"
            else (
                "src_entity_id",
                "dst_entity_id",
            )
        )
        op.execute(
            f"""
            UPDATE {table} t SET relationship_type = 'PART_OF'
            WHERE t.relationship_type = 'SUBSIDIARY_OF'
              AND NOT EXISTS (SELECT 1 FROM {table} p
                              WHERE p.{src} = t.{src} AND p.{dst} = t.{dst} AND p.relationship_type = 'PART_OF')
            """
        )
    op.execute(
        """
        UPDATE entity_relationship r SET relationship_type = 'HAS_SELECTOR'
        FROM entity d
        WHERE r.relationship_type = 'OWNS' AND d.id = r.dst_entity_id AND d.entity_type = 'SELECTOR'
          AND NOT EXISTS (SELECT 1 FROM entity_relationship h
                          WHERE h.src_entity_id = r.src_entity_id AND h.dst_entity_id = r.dst_entity_id
                            AND h.relationship_type = 'HAS_SELECTOR')
        """
    )
    op.execute(
        """
        DELETE FROM entity_relationship r
        USING entity s, entity d
        WHERE s.id = r.src_entity_id AND d.id = r.dst_entity_id AND (
            (r.relationship_type = 'OWNS' AND d.entity_type NOT IN ('ORGANIZATION', 'LOCATION'))
            OR (r.relationship_type IN ('EMAILED', 'CALLED', 'MESSAGED', 'PAID')
                AND (s.entity_type <> 'SELECTOR' OR d.entity_type <> 'SELECTOR'))
        )
        """
    )
    for table in ("entity_relationship", "mention_relationship", "entity_relationship_candidate"):
        op.execute(f"DELETE FROM {table} WHERE relationship_type IN ('SUBSIDIARY_OF', 'SAME_AS')")


def downgrade() -> None:
    """Data-only cleanup; nothing to restore."""
