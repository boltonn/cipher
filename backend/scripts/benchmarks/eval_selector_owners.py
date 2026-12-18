"""How well `shared_contacts` owner suggestions recover known owners (no writes).

For every person with two or more email addresses only they own, hide one address that has
enough contacts, run the proposer as if it were unowned, and count how often it names the right
person, names someone else, or stays silent.

    uv run --no-sync python scripts/benchmarks/eval_selector_owners.py --dataset-name rag
"""

import argparse
import asyncio
import os
import random
from collections import defaultdict

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from cipher.orchestration.selector_owner_suggestions import propose_selector_owners

_OWNED = text(
    """
    WITH owned AS (
        SELECT r.dst_entity_id AS selector_id, min(r.src_entity_id) AS person_id
        FROM entity_relationship r JOIN entity p ON p.id = r.src_entity_id AND p.entity_type = 'PERSON'
        JOIN entity s ON s.id = r.dst_entity_id AND s.display_name LIKE '%@%'
        WHERE r.relationship_type = 'HAS_SELECTOR'
        GROUP BY r.dst_entity_id HAVING count(DISTINCT r.src_entity_id) = 1
    ),
    active AS (
        SELECT entity_id, count(*) AS edges FROM (
            SELECT src_entity_id AS entity_id FROM entity_relationship WHERE dataset_ids @> ARRAY[CAST(:d AS text)] AND relationship_type = 'EMAILED'
            UNION ALL
            SELECT dst_entity_id FROM entity_relationship WHERE dataset_ids @> ARRAY[CAST(:d AS text)] AND relationship_type = 'EMAILED'
        ) e GROUP BY entity_id
    )
    SELECT o.selector_id, o.person_id FROM owned o JOIN active a ON a.entity_id = o.selector_id WHERE a.edges >= 3
    """
)


async def main(dataset_name: str, seed: int) -> None:
    """Hide one known-owned address per person in `dataset_name` and count what the owner proposer suggests."""
    env = os.environ
    url = (
        f"postgresql+asyncpg://{env['POSTGRES__USERNAME']}:{env['POSTGRES__PASSWORD']}"
        f"@{env.get('POSTGRES__HOST', 'localhost')}:{env['POSTGRES__PORT']}/{env['POSTGRES__DATABASE']}"
    )
    engine = create_async_engine(url)
    async with async_sessionmaker(engine)() as session:
        dataset_id = (
            await session.execute(text("SELECT id FROM dataset WHERE name = :n"), {"n": dataset_name})
        ).scalar_one()
        by_person: dict[str, list[str]] = defaultdict(list)
        for selector_id, person_id in (await session.execute(_OWNED, {"d": dataset_id})).all():
            by_person[person_id].append(selector_id)
        rng = random.Random(seed)
        hidden = {rng.choice(sels): person for person, sels in by_person.items() if len(sels) >= 2}
        _, proposals = await propose_selector_owners(session, dataset_id=dataset_id, pretend_unowned=frozenset(hidden))
    await engine.dispose()
    named = {p.dst_entity_id: p.src_entity_id for p in proposals if p.dst_entity_id in hidden}
    right = sum(named[s] == hidden[s] for s in named)
    print(f"people with 2+ addresses: {len(hidden)}")
    print(f"right: {right}  wrong: {len(named) - right}  no suggestion: {len(hidden) - len(named)}")
    print(f"other suggestions (truly unowned addresses): {len(proposals) - len(named)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-name", required=True)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    asyncio.run(main(args.dataset_name, args.seed))
