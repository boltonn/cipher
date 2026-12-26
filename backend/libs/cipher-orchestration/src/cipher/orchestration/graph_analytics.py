"""`cipher graph-analytics`: export a projection, run pygraph in-process, file the results in `entity_graph_metric`."""

from collections import Counter, defaultdict

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from tqdm import tqdm

from cipher.datastores.postgres.repositories import PostgresGraphAnalyticsRepository
from cipher.datastores.postgres.repositories.enrichment_run import PostgresEnrichmentRunRepository
from cipher.orchestration.selector_owner_suggestions import suggest_selector_owners
from cipher.schemas.graph.analytics import GraphMetricsKey


async def graph_analytics_workflow(
    *,
    session: AsyncSession,
    key: GraphMetricsKey,
    resolution: float = 1.0,
    exclude_role_addresses: bool = True,
    copied_together_weight: float = 1.0,
    max_recipients: int = 50,
    run_id: str | None = None,
) -> dict[str, float]:
    """Recompute one dataset's projection end to end. Returns counts for the CLI to print.

    Each node also keeps its neighbours (`NodeMetrics.links`) and the run keeps the community-level
    summary (`progress["overview"]`), so the graph page loads communities, then one community, without
    recomputing the projection.
    """
    from pygraph import AnalyzeConfig, analyze

    repository = PostgresGraphAnalyticsRepository(session=session)
    stages = tqdm(total=5, desc="Graph analytics", unit=" stage")
    stages.set_postfix_str("loading edges")
    edges = await repository.projection_edges(key=key, exclude_role_addresses=exclude_role_addresses)
    if not edges:
        stages.close()
        logger.warning(f"No {key.projection} edges for dataset {key.dataset_id} -- run extract-relationships first")
        return {"nodes": 0, "edges": 0}
    stages.update()
    stages.set_postfix_str("copied-together pairs")
    copied = (
        await repository.copied_together_edges(
            key=key, max_recipients=max_recipients, exclude_role_addresses=exclude_role_addresses
        )
        if copied_together_weight > 0
        else []
    )
    fixed_groups = await repository.saved_group_members(dataset_id=key.dataset_id)
    stages.update()
    stages.set_postfix_str(f"communities and centrality ({len(edges):,} edges)")
    metrics = analyze(
        edges,
        copied_together=copied,
        config=AnalyzeConfig(
            resolution=resolution, copied_together_weight=copied_together_weight, fixed_groups=fixed_groups
        ),
    )
    links: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))
    for edge in edges:
        links[edge.src_id][edge.dst_id][0] += edge.weight
        links[edge.dst_id][edge.src_id][1] += edge.weight
    for node_id, node in metrics.items():
        node.links = [(other, to, back) for other, (to, back) in links.get(node_id, {}).items()]
    stages.update()
    stages.set_postfix_str("saving metrics")
    written = await repository.replace_metrics(key=key, metrics=metrics)
    await session.commit()
    if run_id:
        summary = await repository.community_summary(key)
        await PostgresEnrichmentRunRepository(session=session).set_progress(run_id, {"overview": summary})
        await session.commit()
    stages.update()
    stages.set_postfix_str("address owner suggestions")
    owners = await suggest_selector_owners(session, dataset_id=key.dataset_id)
    stages.update()
    stages.close()
    sizes = Counter(m.community for m in metrics.values())
    return {
        "nodes": written,
        "edges": len(edges),
        "copied_together_pairs": len(copied),
        "saved_groups": len(fixed_groups),
        "owner_suggestions": owners["proposed"],
        "communities": len(sizes),
        "largest_community": max(sizes.values()),
        "parent_communities": len({m.parent_community for m in metrics.values()}),
    }
