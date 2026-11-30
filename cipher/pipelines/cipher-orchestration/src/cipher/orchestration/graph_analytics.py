"""`cipher graph-analytics`: export a projection, run pygraph in-process, file the results on `entity.graph_metrics`."""

from collections import Counter

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.postgres.repositories import PostgresGraphAnalyticsRepository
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
) -> dict[str, float]:
    """Recompute one dataset's projection end to end. Returns counts for the CLI to print."""
    from pygraph import AnalyzeConfig, analyze

    repository = PostgresGraphAnalyticsRepository(session=session)
    edges = await repository.projection_edges(key=key, exclude_role_addresses=exclude_role_addresses)
    if not edges:
        logger.warning(f"No {key.projection} edges for dataset {key.dataset_id} -- run extract-relationships first")
        return {"nodes": 0, "edges": 0}
    copied = (
        await repository.copied_together_edges(
            key=key, max_recipients=max_recipients, exclude_role_addresses=exclude_role_addresses
        )
        if copied_together_weight > 0
        else []
    )
    fixed_groups = await repository.saved_group_members(dataset_id=key.dataset_id)
    metrics = analyze(
        edges,
        copied_together=copied,
        config=AnalyzeConfig(
            resolution=resolution, copied_together_weight=copied_together_weight, fixed_groups=fixed_groups
        ),
    )
    written = await repository.replace_metrics(key=key, metrics=metrics)
    owners = await suggest_selector_owners(session, dataset_id=key.dataset_id)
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
