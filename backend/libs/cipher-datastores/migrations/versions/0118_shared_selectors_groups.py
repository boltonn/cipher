"""Selectors and groups are shared: `dataset_ids` replaces `dataset_id`, one per identifier across datasets.

An exact identifier (an email address, a phone, a list address, a chat id) is one selector or group, in every
dataset its entity is in (kept in step by `cipher_detail_dataset_ids`, which also covers locations and replaces
0117's `cipher_place_dataset_ids`). Selectors and groups that were split per dataset are folded into one through
the usual merge (verified first, then analyst-made, then oldest), then `(selector_type, normalized_value)` and
`(kind, key)` become unique. No downgrade. Revision ID: 0118_shared_selectors_groups. Revises: 0117_location_dataset_ids.
"""

import asyncio

import sqlalchemy as sa
from alembic import op
from loguru import logger
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from cipher.datastores.postgres.repositories._merge import fold_entity
from cipher.datastores.postgres.tables.access import TRIGGER_FUNCTIONS, TRIGGER_SQL

revision = "0118_shared_selectors_groups"
down_revision = "0117_location_dataset_ids"
branch_labels = None
depends_on = None

_KEEP_FIRST = "e.is_verified DESC, e.source = 'MANUAL' DESC, e.date_created, e.id"
_DUPLICATES = (
    f"""SELECT array_agg(s.entity_id ORDER BY {_KEEP_FIRST}) FROM selector s JOIN entity e ON e.id = s.entity_id
    GROUP BY s.selector_type, s.normalized_value HAVING count(*) > 1""",
    f"""SELECT array_agg(g.entity_id ORDER BY {_KEEP_FIRST}) FROM entity_group g JOIN entity e ON e.id = g.entity_id
    GROUP BY g.kind, g.key HAVING count(*) > 1""",
)

_MIRROR_ENTITY = (
    "UPDATE location l SET dataset_ids = e.dataset_ids FROM entity e "
    "WHERE e.location_id = l.id AND cardinality(e.dataset_ids) > 0 AND l.dataset_ids IS DISTINCT FROM e.dataset_ids",
    "UPDATE selector s SET dataset_ids = e.dataset_ids FROM entity e "
    "WHERE e.id = s.entity_id AND cardinality(e.dataset_ids) > 0 AND s.dataset_ids IS DISTINCT FROM e.dataset_ids",
    "UPDATE entity_group g SET dataset_ids = e.dataset_ids FROM entity e "
    "WHERE e.id = g.entity_id AND cardinality(e.dataset_ids) > 0 AND g.dataset_ids IS DISTINCT FROM e.dataset_ids",
)
"""A place's, selector's or group's datasets are exactly its entity's."""


async def _fold_duplicates(url: sa.URL) -> int:
    engine = create_async_engine(url.set(drivername="postgresql+asyncpg"))
    folded = 0
    async with AsyncSession(engine) as session:
        for sql in _DUPLICATES:
            for (entity_ids,) in (await session.execute(text(sql))).all():
                for source_id in entity_ids[1:]:
                    await fold_entity(session, source_id=source_id, target_id=entity_ids[0])
                    folded += 1
        await session.commit()
    await engine.dispose()
    return folded


def upgrade() -> None:
    """Add and backfill `dataset_ids`, drop `dataset_id`, fold the duplicates, then make the identifiers unique."""
    for table in ("selector", "entity_group"):
        op.add_column(table, sa.Column("dataset_ids", ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'")))
        op.execute(
            f"UPDATE {table} d SET dataset_ids = ARRAY(SELECT DISTINCT x FROM unnest("
            "  CASE WHEN d.dataset_id IS NULL THEN '{}'::text[] ELSE ARRAY[d.dataset_id::text] END || e.dataset_ids"
            ") x) FROM entity e WHERE e.id = d.entity_id"
        )
        op.drop_column(table, "dataset_id")
        op.create_index(f"ix_{table}_dataset_ids", table, ["dataset_ids"], postgresql_using="gin")
    op.execute("DROP TRIGGER IF EXISTS cipher_place_dataset_ids ON entity")
    op.execute("DROP FUNCTION IF EXISTS cipher_place_dataset_ids()")
    for statement in TRIGGER_FUNCTIONS:
        op.execute(statement)
    for key in (
        ("entity", "cipher_detail_dataset_ids"),
        ("selector", "cipher_seed_detail_dataset_ids"),
        ("entity_group", "cipher_seed_detail_dataset_ids"),
    ):
        for statement in TRIGGER_SQL[key]:
            op.execute(statement)

    url = op.get_bind().engine.url
    with op.get_context().autocommit_block():
        folded = asyncio.run(_fold_duplicates(url))
    logger.info(f"Folded {folded} duplicate selectors and groups")

    op.create_index("uq_selector_type_value", "selector", ["selector_type", "normalized_value"], unique=True)
    op.create_unique_constraint("uq_entity_group_kind_key", "entity_group", ["kind", "key"])
    for statement in _MIRROR_ENTITY:
        op.execute(statement)


def downgrade() -> None:
    """No downgrade: folded selectors and groups can't be split back per dataset."""
    raise NotImplementedError("0118_shared_selectors_groups has no downgrade")
