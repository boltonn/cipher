"""tag_definition: tags analysts add to the shared vocabulary, with a description.

Revision ID: 0088_tag_definition
Revises: 0087_drop_org_legal_name
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0088_tag_definition"
down_revision: str | None = "0087_drop_org_legal_name"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """CREATE TABLE tag_definition (
            id varchar PRIMARY KEY,
            target_type varchar(7) NOT NULL,
            name varchar NOT NULL,
            description varchar NOT NULL,
            created_by varchar REFERENCES "user"(id) ON DELETE SET NULL,
            date_created timestamptz NOT NULL DEFAULT now()
        )"""
    )
    op.execute("CREATE UNIQUE INDEX uq_tag_definition_name ON tag_definition (target_type, lower(name))")


def downgrade() -> None:
    op.execute("DROP TABLE tag_definition")
