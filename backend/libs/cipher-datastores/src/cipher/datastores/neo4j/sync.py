"""`cipher sync-graph`: copy Postgres entities and relationships into the Neo4j read model.

Incremental by `date_updated` watermark (stored on a `(:SyncState)` node), then a full
id comparison removes anything Postgres no longer has (merged/deleted entities, dropped
edges). `rebuild=True` empties Neo4j first. Re-runnable at any time.
"""

import json
from datetime import datetime

from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_graph_metric import EntityGraphMetricTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.schemas.graph.ontology import EntityType, RelationshipType

_BATCH = 5000
_STATE = "cipher"


def node_label(entity_type: EntityType) -> str:
    """Neo4j label for an entity type (`person` -> `Person`)."""
    return entity_type.value.title().replace("_", "")


async def _run(driver, database: str, query: str, **params):  # noqa: ANN001, ANN202
    records, summary, _ = await driver.execute_query(query, database_=database, **params)
    return records, summary


async def ensure_schema(driver, database: str) -> None:  # noqa: ANN001
    """Unique entity ids and a relationship-id index per type (idempotent)."""
    await _run(driver, database, "CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (n:Entity) REQUIRE n.id IS UNIQUE")
    for relationship_type in RelationshipType:
        name = relationship_type.name
        await _run(driver, database, f"CREATE INDEX rel_{name.lower()}_id IF NOT EXISTS FOR ()-[r:{name}]-() ON (r.id)")


async def _clear(driver, database: str) -> None:  # noqa: ANN001
    while True:
        records, _ = await _run(
            driver, database, "MATCH (n) WITH n LIMIT 10000 DETACH DELETE n RETURN count(*) AS deleted"
        )
        if not records or records[0]["deleted"] == 0:
            return


def _edge_props(edge: EntityRelationshipTable) -> dict:
    props = {
        "id": edge.id,
        "dataset_id": edge.dataset_id,
        "dataset_ids": list(edge.dataset_ids),
        "directed": edge.directed,
        "weight": edge.weight,
        "source": edge.source.name,
        "attributes": json.dumps(edge.attributes or {}),
        "date_observed_start": edge.date_observed_start,
        "date_observed_end": edge.date_observed_end,
        "date_created": edge.date_created,
        "date_updated": edge.date_updated,
    }
    return {key: value for key, value in props.items() if value is not None}


def _graph_metrics():  # noqa: ANN202
    """Every graph-analytics result of the entity as `{"<projection>:<dataset id>": metrics}` (the node property)."""
    metric = EntityGraphMetricTable
    return (
        select(func.jsonb_object_agg(func.concat(metric.projection, ":", metric.dataset_id), metric.metrics))
        .where(metric.entity_id == EntityTable.id)
        .scalar_subquery()
    )


async def _sync_entities(session: AsyncSession, driver, database: str, since: datetime | None) -> int:  # noqa: ANN001
    stmt = select(
        EntityTable.id,
        EntityTable.entity_type,
        EntityTable.display_name,
        EntityTable.dataset_id,
        EntityTable.dataset_ids,
        EntityTable.is_verified,
        _graph_metrics(),
    )
    if since:
        metric = EntityGraphMetricTable
        changed_metrics = select(metric.entity_id).where(
            metric.entity_id == EntityTable.id, metric.date_updated > since
        )
        stmt = stmt.where((EntityTable.date_updated > since) | changed_metrics.exists())
    by_type: dict[EntityType, list[dict]] = {}
    for entity_id, entity_type, name, dataset_id, dataset_ids, verified, metrics in (await session.execute(stmt)).all():
        row = {
            "id": entity_id,
            "display_name": name,
            "dataset_ids": list(dataset_ids),
            "is_verified": verified,
            "graph_metrics": json.dumps(metrics or {}),
        }
        if dataset_id:
            row["dataset_id"] = dataset_id
        by_type.setdefault(entity_type, []).append(row)
    for entity_type, rows in by_type.items():
        for start in range(0, len(rows), _BATCH):
            await _run(
                driver,
                database,
                f"UNWIND $rows AS row MERGE (n:Entity {{id: row.id}}) SET n:{node_label(entity_type)}, "
                f"n.entity_type = $entity_type, n += row",
                rows=rows[start : start + _BATCH],
                entity_type=entity_type.value,
            )
    return sum(len(rows) for rows in by_type.values())


async def _sync_edges(session: AsyncSession, driver, database: str, since: datetime | None) -> int:  # noqa: ANN001
    stmt = select(EntityRelationshipTable)
    if since:
        stmt = stmt.where(EntityRelationshipTable.date_updated > since)
    by_type: dict[RelationshipType, list[dict]] = {}
    for edge in (await session.execute(stmt)).scalars():
        by_type.setdefault(edge.relationship_type, []).append(
            {"src": edge.src_entity_id, "dst": edge.dst_entity_id, "props": _edge_props(edge)}
        )
    changed_ids = [row["props"]["id"] for rows in by_type.values() for row in rows]
    if since and changed_ids:
        for relationship_type in RelationshipType:
            await _run(
                driver,
                database,
                f"UNWIND $ids AS id MATCH ()-[r:{relationship_type.name} {{id: id}}]->() DELETE r",
                ids=changed_ids,
            )
    for relationship_type, rows in by_type.items():
        for start in range(0, len(rows), _BATCH):
            await _run(
                driver,
                database,
                f"UNWIND $rows AS row MATCH (a:Entity {{id: row.src}}), (b:Entity {{id: row.dst}}) "
                f"CREATE (a)-[r:{relationship_type.name}]->(b) SET r = row.props",
                rows=rows[start : start + _BATCH],
            )
    return len(changed_ids)


async def _prune(session: AsyncSession, driver, database: str) -> dict[str, int]:  # noqa: ANN001
    entity_ids = set((await session.execute(select(EntityTable.id))).scalars())
    edge_ids = set((await session.execute(select(EntityRelationshipTable.id))).scalars())
    graph_nodes, _ = await _run(driver, database, "MATCH (n:Entity) RETURN n.id AS id")
    graph_edges, _ = await _run(driver, database, "MATCH ()-[r]->() WHERE r.id IS NOT NULL RETURN r.id AS id")
    stale_nodes = [r["id"] for r in graph_nodes if r["id"] not in entity_ids]
    stale_edges = [r["id"] for r in graph_edges if r["id"] not in edge_ids]
    for start in range(0, len(stale_edges), _BATCH):
        for relationship_type in RelationshipType:
            await _run(
                driver,
                database,
                f"UNWIND $ids AS id MATCH ()-[r:{relationship_type.name} {{id: id}}]->() DELETE r",
                ids=stale_edges[start : start + _BATCH],
            )
    for start in range(0, len(stale_nodes), _BATCH):
        await _run(
            driver,
            database,
            "UNWIND $ids AS id MATCH (n:Entity {id: id}) DETACH DELETE n",
            ids=stale_nodes[start : start + _BATCH],
        )
    return {"nodes_removed": len(stale_nodes), "edges_removed": len(stale_edges)}


async def sync_graph(*, session: AsyncSession, driver, database: str = "neo4j", rebuild: bool = False) -> dict:  # noqa: ANN001
    """Bring Neo4j in line with Postgres. Returns counts for the CLI to print."""
    await ensure_schema(driver, database)
    if rebuild:
        await _clear(driver, database)
    started = (await session.execute(select(func.now()))).scalar_one()
    state, _ = await _run(driver, database, "MATCH (s:SyncState {name: $name}) RETURN s.date_synced AS d", name=_STATE)
    since = None if rebuild or not state else state[0]["d"].to_native()
    logger.info(f"Syncing graph to Neo4j {'from scratch' if since is None else f'since {since}'}")

    counts = {
        "nodes_written": await _sync_entities(session, driver, database, since),
        "edges_written": await _sync_edges(session, driver, database, since),
        **await _prune(session, driver, database),
    }
    await _run(driver, database, "MERGE (s:SyncState {name: $name}) SET s.date_synced = $at", name=_STATE, at=started)
    return counts
