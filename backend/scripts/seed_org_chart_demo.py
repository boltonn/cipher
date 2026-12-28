#!/usr/bin/env python3
"""Seed a synthetic organization hierarchy for prototyping the organization page.

Creates (or rebuilds) the `org-chart-demo (synthetic)` dataset: one fictional
company with divisions/departments/offices (`part_of`), ~60 people tied to units
by `employed_by` / `member_of` (with a `role`), and a few outsiders connected by
`emailed` / `co_mention_of`, plus a few pending `employed_by` suggestions. Everything is fake and dataset-scoped, so
re-running deletes and recreates it (entities another dataset also holds just leave it).

Usage:
    uv run python scripts/seed_org_chart_demo.py
"""

from __future__ import annotations

import asyncio
import random
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from cipher.api.settings import Settings
from cipher.datastores.postgres.repositories.dataset import PostgresDatasetRepository
from cipher.datastores.postgres.repositories.entity import PostgresEntityRepository
from cipher.datastores.postgres.shared_rows import delete_or_detach_dataset
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.entity_relationship_candidate import EntityRelationshipCandidateTable
from cipher.schemas.graph.entity import EntityCreate
from cipher.schemas.graph.entity_relationship import RelationshipCandidateMethod
from cipher.schemas.graph.ontology import EntitySource, EntityType, RelationshipSource, RelationshipType
from cipher.schemas.ingestion.dataset import DatasetCreate

DATASET_NAME = "org-chart-demo (synthetic)"

# name, category, parent name
UNITS: list[tuple[str, str, str | None]] = [
    ("Halcyon Maritime Group", "company", None),
    ("Halcyon Shipping", "division", "Halcyon Maritime Group"),
    ("Fleet Operations", "department", "Halcyon Shipping"),
    ("Crewing", "department", "Halcyon Shipping"),
    ("Rotterdam Office", "office", "Fleet Operations"),
    ("Singapore Office", "office", "Fleet Operations"),
    ("Halcyon Port Services", "division", "Halcyon Maritime Group"),
    ("Terminal Operations", "department", "Halcyon Port Services"),
    ("Customs Brokerage", "department", "Halcyon Port Services"),
    ("Corporate", "division", "Halcyon Maritime Group"),
    ("Finance", "department", "Corporate"),
    ("Legal & Compliance", "department", "Corporate"),
    ("IT", "department", "Corporate"),
    ("Treasury", "team", "Finance"),
]

ROLES: dict[str, list[str]] = {
    "company": ["Chief Executive Officer", "Chief Operating Officer", "Board Member"],
    "division": ["Managing Director", "Head of Strategy", "Executive Assistant"],
    "department": ["Department Head", "Senior Analyst", "Coordinator", "Specialist", "Manager"],
    "office": ["Office Manager", "Port Captain", "Operations Clerk", "Superintendent"],
    "team": ["Treasury Lead", "Analyst"],
}

GIVEN = [
    "Amara",
    "Bjorn",
    "Chen",
    "Dalia",
    "Emre",
    "Farah",
    "Goran",
    "Hana",
    "Idris",
    "Jonas",
    "Keiko",
    "Lars",
    "Mei",
    "Nadia",
    "Omar",
    "Priya",
    "Quentin",
    "Rosa",
    "Sven",
    "Tariq",
    "Ulla",
    "Viktor",
    "Wen",
    "Yara",
    "Zeke",
]
FAMILY = [
    "Okafor",
    "Lindqvist",
    "Huang",
    "Haddad",
    "Yilmaz",
    "Nasser",
    "Petrovic",
    "Sato",
    "Abdi",
    "Becker",
    "Tanaka",
    "Nilsen",
    "Lin",
    "Karimi",
    "Farouk",
    "Raman",
    "Dubois",
    "Alvarez",
    "Holm",
    "Siddiqui",
    "Berg",
    "Volkov",
    "Zhou",
    "Mansour",
    "Cole",
]


async def main() -> None:
    """Rebuild the synthetic dataset's units, people and edges."""
    settings = Settings()
    if (pg := settings.postgres) is None:
        raise SystemExit("Set the POSTGRES__* settings first")
    engine = create_async_engine(f"postgresql+asyncpg://{pg.username}:{pg.password}@{pg.host}:{pg.port}/{pg.database}")
    rng = random.Random(7)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        dataset = await PostgresDatasetRepository(session=session).add_dataset(
            DatasetCreate(name=DATASET_NAME, description="Fake company hierarchy for the organization page prototype")
        )
        await session.commit()
        await delete_or_detach_dataset(session, EntityTable, dataset_id=dataset.id)
        await session.commit()
        entities = PostgresEntityRepository(session=session)

        async def new_entity(name: str, entity_type: EntityType, *, tags: list[str] | None = None) -> str:
            entity = await entities.create_entity(
                EntityCreate(
                    dataset_ids=[dataset.id],
                    entity_type=entity_type,
                    display_name=name,
                    source=EntitySource.IMPORT,
                    is_verified=True,
                    tags=tags or [],
                )
            )
            await session.commit()
            return entity.id

        unit_ids: dict[str, str] = {}
        for name, category, _ in UNITS:
            unit_ids[name] = await new_entity(name, EntityType.ORGANIZATION, tags=[category])
        for name, _, parent in UNITS:
            if parent:
                await entities.set_organization_parent(unit_ids[name], unit_ids[parent])
                await session.commit()

        names = rng.sample([f"{g} {f}" for g in GIVEN for f in FAMILY], 72)
        person_ids = [await new_entity(name, EntityType.PERSON) for name in names]
        now = datetime.now(UTC)

        def edge(src: str, dst: str, rel: RelationshipType, **kw) -> EntityRelationshipTable:
            start = now - timedelta(days=rng.randint(200, 2000))
            return EntityRelationshipTable(
                dataset_ids=[dataset.id],
                src_entity_id=src,
                dst_entity_id=dst,
                relationship_type=rel,
                directed=rel != RelationshipType.CO_MENTION_OF,
                date_observed_start=start,
                date_observed_end=start + timedelta(days=rng.randint(30, 900)),
                **kw,
            )

        people = iter(person_ids)
        for name, category, _ in UNITS:
            for _ in range(rng.randint(2, 6)):
                person_id = next(people)
                source = rng.choice(
                    [RelationshipSource.IMPORT, RelationshipSource.EXTRACTION, RelationshipSource.MANUAL]
                )
                session.add(
                    edge(
                        person_id,
                        unit_ids[name],
                        RelationshipType.EMPLOYED_BY
                        if category != "company" or rng.random() < 0.7
                        else RelationshipType.MEMBER_OF,
                        source=source,
                        attributes={"role": rng.choice(ROLES[category])} if rng.random() < 0.85 else {},
                    )
                )
        outsiders = list(people)
        units = list(unit_ids.values())
        for person_id in outsiders:
            rel = rng.choice([RelationshipType.EMAILED, RelationshipType.CO_MENTION_OF])
            session.add(
                edge(
                    person_id,
                    rng.choice(units),
                    rel,
                    source=RelationshipSource.SELECTOR_INFERENCE
                    if rel == RelationshipType.EMAILED
                    else RelationshipSource.CO_MENTION,
                    weight=rng.randint(1, 40),
                    attributes={},
                )
            )
        # Pending suggestions, as `extract-signatures` + `resolve-entities` would leave them for review.
        suggested_names = rng.sample([f"{g} {f}" for g in GIVEN for f in FAMILY if f"{g} {f}" not in names], 6)
        for name in suggested_names:
            category_unit = rng.choice(UNITS)
            session.add(
                EntityRelationshipCandidateTable(
                    dataset_id=dataset.id,
                    src_entity_id=await new_entity(name, EntityType.PERSON),
                    dst_entity_id=unit_ids[category_unit[0]],
                    relationship_type=RelationshipType.EMPLOYED_BY,
                    confidence=rng.choice([0.7, 0.9]),
                    method=RelationshipCandidateMethod.LLM,
                    attributes={"role": rng.choice(ROLES[category_unit[1]])},
                )
            )
        await session.commit()
        print(f"{DATASET_NAME}: {len(UNITS)} units, {len(person_ids)} people (dataset {dataset.id})")
        print(f"Open /organizations/{unit_ids['Halcyon Maritime Group']}")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
