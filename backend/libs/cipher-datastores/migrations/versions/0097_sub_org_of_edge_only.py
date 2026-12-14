"""An organization's parent lives only on its `sub_org_of` edge: `organization.parent_id` is dropped.

Any parent the column held without its mirrored edge gets the edge first (manual, in the unit's datasets).

Revision ID: 0097_sub_org_of_edge_only
Revises: 0096_org_tags_country_codes
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0097_sub_org_of_edge_only"
down_revision: str | None = "0096_org_tags_country_codes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO entity_relationship (id, dataset_id, dataset_ids, src_entity_id, dst_entity_id, relationship_type,
                                         directed, source, attributes, weight, date_created, date_updated)
        SELECT gen_random_uuid()::text, e.dataset_id, e.dataset_ids, o.entity_id, o.parent_id, 'SUB_ORG_OF',
               true, 'MANUAL', '{}'::jsonb, 1.0, now(), now()
        FROM organization o JOIN entity e ON e.id = o.entity_id
        WHERE o.parent_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM entity_relationship r
            WHERE r.src_entity_id = o.entity_id AND r.dst_entity_id = o.parent_id AND r.relationship_type = 'SUB_ORG_OF'
        )
        """
    )
    op.drop_index("ix_organization_parent_id", table_name="organization", if_exists=True)
    op.drop_column("organization", "parent_id")


def downgrade() -> None:
    op.add_column(
        "organization",
        sa.Column("parent_id", sa.String(), sa.ForeignKey("entity.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_organization_parent_id", "organization", ["parent_id"])
    op.execute(
        "UPDATE organization o SET parent_id = r.dst_entity_id FROM entity_relationship r "
        "WHERE r.src_entity_id = o.entity_id AND r.relationship_type = 'SUB_ORG_OF'"
    )
