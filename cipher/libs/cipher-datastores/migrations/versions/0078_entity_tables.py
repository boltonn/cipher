"""One record per thing: `entity` holds the shared fields, detail tables only type-specific ones.

docs/proposals/entity-tables.md.

- `entity.is_provisional` stores "auto-created, not yet merged or promoted", which was inferred from
  "has no person / location row and isn't manual". Backfilled with that rule.
- Every person entity gets its `person` row and every organization entity its `organization` row
  (empty until there is something to put in them). A person row without an entity gets one.
- `person` drops what `entity` already holds (name, aliases, notes, tags, is_verified, source);
  `organization` drops its unused `aliases`. Values move onto the entity first where it lacked them.
- `person.id` references `entity.id` (ON DELETE CASCADE), so a person row can't outlive its entity.
- Phone selectors get a suffix index: a national number (`2158952372`) finds the same number written
  with its country code (`+12158952372`).

Run `cipher rekey --name-keys` afterwards only if a person row had no entity (the migration keys
those itself).

Revision ID: 0078_entity_tables
Revises: 0077_pending_indexes
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0078_entity_tables"
down_revision: str | None = "0077_pending_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PERSON_COPIES = ("name", "aliases", "notes", "tags", "is_verified", "source")


def upgrade() -> None:
    """Add the provisional flag, fill detail rows, drop the duplicated person columns."""
    op.add_column("entity", sa.Column("is_provisional", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute(
        """
        UPDATE entity SET is_provisional = true
        WHERE entity_type IN ('PERSON', 'ORGANIZATION', 'LOCATION')
          AND source <> 'MANUAL' AND person_id IS NULL AND location_id IS NULL
        """
    )
    op.create_index("ix_entity_provisional", "entity", ["entity_type"], postgresql_where=sa.text("is_provisional"))

    # A person row with no entity becomes one (it was a canonical person all along).
    from cipher.datastores.postgres.utils import normalize_name

    bind = op.get_bind()
    orphans = bind.execute(
        sa.text(
            "SELECT id, name, aliases, notes, tags, is_verified, source, date_created FROM person p "
            "WHERE NOT EXISTS (SELECT 1 FROM entity e WHERE e.id = p.id)"
        )
    ).mappings()
    for row in orphans:
        display_name = row["name"] or "Unnamed Person"
        bind.execute(
            sa.text(
                "INSERT INTO entity (id, entity_type, display_name, display_name_normalized, aliases, tags, notes, "
                "source, is_verified, is_provisional, person_id, dataset_ids, graph_metrics, date_created, "
                "date_updated) VALUES (:id, 'PERSON', :display_name, :normalized, :aliases, :tags, :notes, :source, "
                ":is_verified, false, :id, '{}', '{}', :date_created, now())"
            ).bindparams(sa.bindparam("aliases", type_=JSONB), sa.bindparam("tags", type_=JSONB)),
            {
                **row,
                "display_name": display_name,
                "normalized": normalize_name(display_name),
            },
        )
        _key_entity(bind, entity_id=row["id"], display_name=display_name, aliases=row["aliases"])

    # Values only the person row had move onto the entity.
    op.execute(
        """
        UPDATE entity e SET
            notes = coalesce(e.notes, p.notes),
            is_verified = e.is_verified OR p.is_verified,
            aliases = (SELECT coalesce(jsonb_agg(DISTINCT a), '[]'::jsonb)
                       FROM jsonb_array_elements(e.aliases || p.aliases) a),
            tags = (SELECT coalesce(jsonb_agg(DISTINCT t), '[]'::jsonb)
                    FROM jsonb_array_elements(e.tags || p.tags) t)
        FROM person p WHERE p.id = e.id
        """
    )
    op.drop_index("ix_person_name_trgm", table_name="person", if_exists=True)
    op.drop_index("ix_person_tags_gin", table_name="person", if_exists=True)
    op.drop_index("ix_person_name", table_name="person", if_exists=True)
    op.drop_index("ix_person_is_verified", table_name="person", if_exists=True)
    for column in _PERSON_COPIES:
        op.drop_column("person", column)
    op.drop_column("organization", "aliases")

    op.execute(
        """
        INSERT INTO person (id, date_created, date_updated)
        SELECT e.id, e.date_created, now() FROM entity e
        WHERE e.entity_type = 'PERSON' AND NOT EXISTS (SELECT 1 FROM person p WHERE p.id = e.id)
        """
    )
    op.execute("UPDATE entity SET person_id = id WHERE entity_type = 'PERSON' AND person_id IS DISTINCT FROM id")
    op.execute(
        """
        INSERT INTO organization (id, entity_id, date_created, date_updated)
        SELECT gen_random_uuid()::text, e.id, e.date_created, now() FROM entity e
        WHERE e.entity_type = 'ORGANIZATION'
          AND NOT EXISTS (SELECT 1 FROM organization o WHERE o.entity_id = e.id)
        """
    )
    op.create_foreign_key("fk_person_entity", "person", "entity", ["id"], ["id"], ondelete="CASCADE")

    op.execute(
        "CREATE INDEX ix_selector_phone_suffix ON selector (reverse(normalized_value) text_pattern_ops) "
        "WHERE selector_type = 'PHONE'"
    )
    # The dataset-detach trigger now drops leftover provisional entities by the stored flag.
    from cipher.datastores.postgres.tables.access import access_sql

    for statement in access_sql():
        op.execute(statement)


def _key_entity(bind, *, entity_id: str, display_name: str, aliases: list[str]) -> None:
    from cipher.names import entity_keys

    for key_type, key in entity_keys(display_name, aliases or []):
        bind.execute(
            sa.text(
                "INSERT INTO entity_name_key (entity_id, key_type, key) VALUES (:id, :kt, :k) ON CONFLICT DO NOTHING"
            ),
            {"id": entity_id, "kt": key_type, "k": key},
        )


def downgrade() -> None:
    """Restore the person copies from the entity (detail rows created here stay)."""
    op.execute("DROP INDEX IF EXISTS ix_selector_phone_suffix")
    op.drop_constraint("fk_person_entity", "person", type_="foreignkey")
    op.add_column("organization", sa.Column("aliases", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")))
    op.add_column("person", sa.Column("name", sa.String(255), nullable=True))
    op.add_column("person", sa.Column("aliases", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")))
    op.add_column("person", sa.Column("notes", sa.String(), nullable=True))
    op.add_column("person", sa.Column("tags", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")))
    op.add_column("person", sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("person", sa.Column("source", sa.String(15), nullable=False, server_default="MANUAL"))
    op.execute(
        """
        UPDATE person p SET name = nullif(e.display_name, 'Unnamed Person'), aliases = e.aliases, notes = e.notes,
            tags = e.tags, is_verified = e.is_verified,
            source = CASE WHEN e.source = 'FACE_CLUSTERING' THEN 'FACE_CLUSTERING' ELSE 'MANUAL' END
        FROM entity e WHERE e.id = p.id
        """
    )
    op.create_index("ix_person_is_verified", "person", ["is_verified"])
    op.create_index("ix_person_name", "person", ["name"])
    op.create_index("ix_person_tags_gin", "person", ["tags"], postgresql_using="gin")
    op.create_index(
        "ix_person_name_trgm", "person", ["name"], postgresql_using="gin", postgresql_ops={"name": "gin_trgm_ops"}
    )
    op.drop_index("ix_entity_provisional", table_name="entity")
    op.drop_column("entity", "is_provisional")
