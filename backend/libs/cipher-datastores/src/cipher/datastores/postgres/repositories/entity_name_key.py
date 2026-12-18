"""Materialized name-blocking index for entity resolution (`entity_name_key`).

Two entry points:

* `refresh_entity_name_keys(...)` -- recompute one entity's key rows inside the
  caller's transaction. Wired into every `entity` write path.
* `PostgresEntityNameKeyRepository` -- `refresh_batch` for the backfill sweep,
  `candidates` for the resolution blocker, plus stats/reset helpers.

Only person / organization / location entities are keyed; selectors resolve by
exact value, not by name.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import String, cast, delete, func, select
from sqlalchemy.dialects.postgresql import ARRAY, insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.tables.entity import EntityTable, resolvable_in
from cipher.datastores.postgres.tables.entity_name_key import EntityNameKeyTable
from cipher.datastores.postgres.utils import affected_rows
from cipher.names import entity_keys
from cipher.schemas.graph.ontology import EntityType

_KEYED_TYPES: frozenset[EntityType] = frozenset({EntityType.PERSON, EntityType.ORGANIZATION, EntityType.LOCATION})
# asyncpg caps a statement at 32767 bind params; 3 columns per row -> stay well under.
_INSERT_CHUNK = 5000
_SELECT_CHUNK = 2000
# `entity_name_key.key` is varchar(255); a longer key only comes from a run-on list of names and never matches.
_MAX_KEY_LENGTH = 255


def _pairs_for(entity_type: EntityType, display_name: str | None, aliases: Iterable[str]) -> set[tuple[str, str]]:
    if entity_type not in _KEYED_TYPES:
        return set()
    return {(kt, k) for kt, k in entity_keys(display_name or "", aliases or []) if len(k) <= _MAX_KEY_LENGTH}


async def _replace_keys(session: AsyncSession, entity_id: str, pairs: set[tuple[str, str]]) -> int:
    await session.execute(delete(EntityNameKeyTable).where(EntityNameKeyTable.entity_id == entity_id))
    if not pairs:
        return 0
    await session.execute(
        pg_insert(EntityNameKeyTable)
        .values([{"entity_id": entity_id, "key_type": kt, "key": k} for kt, k in pairs])
        .on_conflict_do_nothing()
    )
    return len(pairs)


async def refresh_entity_name_keys(
    session: AsyncSession,
    *,
    entity_id: str,
    entity_type: EntityType,
    display_name: str | None,
    aliases: Iterable[str] = (),
) -> int:
    """Recompute one entity's `entity_name_key` rows. Does not commit -- runs in the caller's txn."""
    return await _replace_keys(session, entity_id, _pairs_for(entity_type, display_name, aliases))


def _pairs_table(key_types: list[str], keys: list[str]):  # noqa: ANN202
    """`(key_type, key)` pairs as a derived table: a join scales where a tuple `IN` of thousands overflows the stack."""
    return (
        func.unnest(cast(key_types, ARRAY(String)), cast(keys, ARRAY(String)))
        .table_valued("key_type", "key")
        .render_derived(name="wanted")
    )


@dataclass(frozen=True, slots=True)
class EntityKeyInput:
    """One entity to (re)key, as read from the `entity` table by the backfill sweep."""

    entity_id: str
    entity_type: EntityType
    display_name: str
    aliases: tuple[str, ...] = ()


class PostgresEntityNameKeyRepository:
    """Batch maintenance and candidate lookup over `entity_name_key`."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def refresh_batch(self, items: Sequence[EntityKeyInput]) -> dict[str, int]:
        """Recompute keys for a batch of entities. Commits per insert chunk."""
        entity_ids = [it.entity_id for it in items]
        keyed = 0
        rows: list[dict[str, str]] = []
        for start in range(0, len(entity_ids), _SELECT_CHUNK):
            chunk = entity_ids[start : start + _SELECT_CHUNK]
            await self.session.execute(delete(EntityNameKeyTable).where(EntityNameKeyTable.entity_id.in_(chunk)))
        for it in items:
            pairs = _pairs_for(it.entity_type, it.display_name, it.aliases)
            if pairs:
                keyed += 1
            rows.extend({"entity_id": it.entity_id, "key_type": kt, "key": k} for kt, k in pairs)

        written = 0
        for start in range(0, len(rows), _INSERT_CHUNK):
            batch = rows[start : start + _INSERT_CHUNK]
            await self.session.execute(pg_insert(EntityNameKeyTable).values(batch).on_conflict_do_nothing())
            written += len(batch)
            await self.session.commit()
        if not rows:
            await self.session.commit()
        return {"entities_keyed": keyed, "keys_written": written}

    async def candidates(
        self,
        *,
        keys: set[tuple[str, str]],
        dataset_id: str | None,
        entity_type: EntityType | None = None,
        cross_dataset: bool = False,
        exclude_entity_id: str | None = None,
        per_key_cap: int = 200,
        limit: int = 50,
    ) -> list[tuple[str, list[str]]]:
        """Entities sharing a blocking key with `keys`, best (most keys matched) first.

        Any single `(key_type, key)` matching more than `per_key_cap` entities is
        dropped as non-discriminative -- so a name whose surname is `li` still
        blocks on its precise keys without dragging in thousands of rows.
        Returns `(entity_id, [matched_key_types])`.
        """
        found = await self.candidates_many(
            {"": (keys, entity_type)},
            dataset_id=dataset_id,
            cross_dataset=cross_dataset,
            exclude_entity_id=exclude_entity_id,
            per_key_cap=per_key_cap,
            limit=limit,
        )
        return found.get("", [])

    async def candidates_many(
        self,
        requests: dict[str, tuple[set[tuple[str, str]], EntityType | None]],
        *,
        dataset_id: str | None,
        cross_dataset: bool = False,
        exclude_entity_id: str | None = None,
        per_key_cap: int = 200,
        limit: int = 50,
    ) -> dict[str, list[tuple[str, list[str]]]]:
        """`candidates` for many names in two queries: `{request key: (keys, entity_type)}` -> results per key."""
        if dataset_id is None and not cross_dataset:
            raise ValueError("Blocking candidates need a dataset_id unless cross_dataset")
        pairs = sorted({pair for keys, _ in requests.values() for pair in keys})
        if not pairs:
            return {}
        ek = EntityNameKeyTable
        wanted = _pairs_table([kt for kt, _ in pairs], [k for _, k in pairs])
        hot = {
            (kt, k)
            for kt, k in await self.session.execute(
                select(ek.key_type, ek.key)
                .join(wanted, (wanted.c.key_type == ek.key_type) & (wanted.c.key == ek.key))
                .group_by(ek.key_type, ek.key)
                .having(func.count() > per_key_cap)
            )
        }
        usable = [pair for pair in pairs if pair not in hot]
        if not usable:
            return {}
        wanted = _pairs_table([kt for kt, _ in usable], [k for _, k in usable])
        stmt = (
            select(ek.key_type, ek.key, ek.entity_id, EntityTable.entity_type)
            .join(wanted, (wanted.c.key_type == ek.key_type) & (wanted.c.key == ek.key))
            .join(EntityTable, EntityTable.id == ek.entity_id)
        )
        if not cross_dataset and dataset_id is not None:
            stmt = stmt.where(resolvable_in(dataset_id))
        if exclude_entity_id is not None:
            stmt = stmt.where(ek.entity_id != exclude_entity_id)
        by_pair: dict[tuple[str, str], list[tuple[str, EntityType]]] = {}
        for key_type, key, entity_id, entity_type in await self.session.execute(stmt):
            by_pair.setdefault((key_type, key), []).append((entity_id, entity_type))
        out: dict[str, list[tuple[str, list[str]]]] = {}
        for request_key, (keys, entity_type) in requests.items():
            matched: dict[str, set[str]] = {}
            for key_type, key in keys:
                for entity_id, found_type in by_pair.get((key_type, key), ()):
                    if entity_type is None or found_type == entity_type:
                        matched.setdefault(entity_id, set()).add(key_type)
            best = sorted(matched.items(), key=lambda item: len(item[1]), reverse=True)[:limit]
            if best:
                out[request_key] = [(entity_id, sorted(key_types)) for entity_id, key_types in best]
        return out

    async def count(self) -> int:
        """Total key rows -- for the backfill CLI summary."""
        return (await self.session.execute(select(func.count()).select_from(EntityNameKeyTable))).scalar_one()

    async def delete_all(self) -> int:
        """Drop every key row (used by `cipher rekey --name-keys --purge-name-keys`)."""
        result = await self.session.execute(delete(EntityNameKeyTable))
        await self.session.commit()
        return affected_rows(result)
