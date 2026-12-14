"""Organization category becomes an entity tag; every stored country becomes an ISO 3166-1 alpha-2 code.

`organization.category` values are added to their entity's `tags` (with a described tag definition) and
the column is dropped. Countries on `location`, `organization`, `person.nationalities` and nationality
mentions are rewritten as alpha-2 (`USA`, `United States` -> `US`); a value that names no one country is
left as it is.

Revision ID: 0096_org_tags_country_codes
Revises: 0095_name_group_ambiguous
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0096_org_tags_country_codes"
down_revision: str | None = "0095_name_group_ambiguous"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _category_to_tags(bind: sa.Connection) -> None:
    rows = bind.execute(
        sa.text(
            "SELECT DISTINCT lower(trim(category)) FROM organization "
            "WHERE category IS NOT NULL AND trim(category) <> ''"
        )
    ).scalars()
    for name in rows:
        bind.execute(
            sa.text(
                "INSERT INTO tag_definition (id, target_type, name, description) "
                "SELECT gen_random_uuid()::text, 'ENTITY', :name, :description "
                "WHERE NOT EXISTS (SELECT 1 FROM tag_definition WHERE target_type = 'ENTITY' AND lower(name) = :name)"
            ),
            {"name": name, "description": f"Kind of organization: {name}"},
        )
    bind.execute(
        sa.text(
            "UPDATE entity e SET tags = e.tags || jsonb_build_array(lower(trim(o.category))) "
            "FROM organization o WHERE o.entity_id = e.id AND o.category IS NOT NULL AND trim(o.category) <> '' "
            "AND NOT e.tags @> jsonb_build_array(lower(trim(o.category)))"
        )
    )


def _country_codes(bind: sa.Connection) -> None:
    from cipher.places import country_code

    def recode(values) -> dict[str, str]:  # noqa: ANN001
        return {v: code for v in values if v and (code := country_code(v)) and code != v}

    for table in ("location", "organization"):
        for old, new in recode(bind.execute(sa.text(f"SELECT DISTINCT country FROM {table}")).scalars()).items():
            bind.execute(sa.text(f"UPDATE {table} SET country = :new WHERE country = :old"), {"old": old, "new": new})
    nationalities = recode(bind.execute(sa.text("SELECT DISTINCT unnest(nationalities) FROM person")).scalars())
    for old, new in nationalities.items():
        bind.execute(
            sa.text(
                "UPDATE person SET nationalities = ARRAY(SELECT DISTINCT unnest(array_replace(nationalities, :old, :new))) "
                "WHERE :old = ANY(nationalities)"
            ),
            {"old": old, "new": new},
        )
    claimed = bind.execute(
        sa.text("SELECT DISTINCT normalized_value FROM mention WHERE entity_attribute = 'nationality'")
    ).scalars()
    for old, new in recode(claimed).items():
        bind.execute(
            sa.text(
                "UPDATE mention SET normalized_value = :new "
                "WHERE entity_attribute = 'nationality' AND normalized_value = :old"
            ),
            {"old": old, "new": new},
        )


def upgrade() -> None:
    bind = op.get_bind()
    _category_to_tags(bind)
    op.drop_index("ix_organization_category", table_name="organization", if_exists=True)
    op.drop_column("organization", "category")
    _country_codes(bind)


def downgrade() -> None:
    op.add_column("organization", sa.Column("category", sa.String(), nullable=True))
    op.create_index("ix_organization_category", "organization", ["category"])
