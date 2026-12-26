"""Projections out of `entity_relationship` and `graph-analytics` results into `entity_graph_metric`."""

import heapq
from collections import defaultdict
from datetime import datetime

from sqlalchemy import and_, delete, func, insert, literal, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from cipher.datastores.base.graph_analytics import GraphAnalyticsRepository
from cipher.datastores.postgres.tables.entity import EntityTable
from cipher.datastores.postgres.tables.entity_graph_metric import EntityGraphMetricTable
from cipher.datastores.postgres.tables.entity_relationship import EntityRelationshipTable
from cipher.datastores.postgres.tables.group import GroupTable
from cipher.datastores.postgres.tables.selector import SelectorTable
from cipher.datastores.postgres.utils import any_of
from cipher.names import is_role_address
from cipher.schemas.graph.analytics import (
    CommunityEdge,
    CommunitySummary,
    GraphEdge,
    GraphMetricsKey,
    GraphOverview,
    GraphOverviewParameters,
    GraphProjection,
    NodeMetrics,
    OverviewEdge,
    OverviewNode,
)
from cipher.schemas.graph.entity import entity_label
from cipher.schemas.graph.group import GroupKind
from cipher.schemas.graph.ontology import EntityType, RelationshipType, SelectorType

_WRITE_CHUNK = 5000


def _of_key(key: GraphMetricsKey) -> list:
    """The `entity_graph_metric` rows of one graph-analytics result (dataset + projection)."""
    return [
        EntityGraphMetricTable.dataset_id == key.dataset_id,
        EntityGraphMetricTable.projection == str(key.projection),
    ]


_TOP_MEMBERS = 3
_OUTLIER_SCORE = 0.8
_OUTLIERS_KEPT = 200
# An opened community draws at most this many members (most important first), outside neighbours
# (most email with it first) and edges (heaviest first): past that a canvas is unreadable and the
# response stops being sub-second.
_MEMBERS_DRAWN = 1000
_OUTSIDE_DRAWN = 300
_EDGES_DRAWN = 10_000

_COMMUNICATION_SQL = text(
    """
    WITH owners AS (
        SELECT dst_entity_id AS selector_id, min(src_entity_id) AS owner_id
        FROM entity_relationship
        WHERE relationship_type = :has_selector
        GROUP BY dst_entity_id
        HAVING count(DISTINCT src_entity_id) = 1
    )
    SELECT coalesce(src_owner.owner_id, r.src_entity_id) AS src_id,
           coalesce(dst_owner.owner_id, r.dst_entity_id) AS dst_id,
           sum(coalesce(r.weight, 1)) AS weight
    FROM entity_relationship r
    LEFT JOIN owners src_owner ON src_owner.selector_id = r.src_entity_id
    LEFT JOIN owners dst_owner ON dst_owner.selector_id = r.dst_entity_id
    WHERE r.relationship_type = :emailed AND r.dataset_ids @> ARRAY[CAST(:dataset_id AS text)]
    GROUP BY 1, 2
    """
)


_OWNERS_CTE = """
    owners AS (
        SELECT dst_entity_id AS selector_id, min(src_entity_id) AS owner_id
        FROM entity_relationship
        WHERE relationship_type = :has_selector
        GROUP BY dst_entity_id
        HAVING count(DISTINCT src_entity_id) = 1
    )"""

# Pairs of recipients (To / Cc) of the same email, each email adding 1 / (recipients - 1) to every
# pair on it, so a three-person thread outweighs an all-staff announcement; above :max_recipients
# an email adds nothing.
_COPIED_TOGETHER_SQL = text(
    f"""
    WITH {_OWNERS_CTE},
    recipients AS (
        SELECT DISTINCT m.mentioned_id AS email_id, coalesce(o.owner_id, m.entity_id) AS node_id
        FROM mention m
        LEFT JOIN owners o ON o.selector_id = m.entity_id
        WHERE m.dataset_ids @> ARRAY[CAST(:dataset_id AS text)] AND m.selector_type = :email AND m.entity_id IS NOT NULL
          AND m.field_path ~ '^header\\.(to|cc)\\['
    ),
    sized AS (
        SELECT email_id, node_id, count(*) OVER (PARTITION BY email_id) AS size FROM recipients
    )
    SELECT a.node_id, b.node_id, sum(1.0 / (a.size - 1))
    FROM sized a JOIN sized b ON a.email_id = b.email_id AND a.node_id < b.node_id
    WHERE a.size BETWEEN 2 AND :max_recipients
    GROUP BY 1, 2
    """
)


class PostgresGraphAnalyticsRepository(GraphAnalyticsRepository):
    """Reads projections for `pygraph` and files its results per `GraphMetricsKey`."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def projection_edges(self, *, key: GraphMetricsKey, exclude_role_addresses: bool = True) -> list[GraphEdge]:
        """The projection's directed, weighted edges (selectors rolled up to their sole owner).

        Args:
            key: Projection + dataset.
            exclude_role_addresses: Drop edges touching an unowned `info@` / `noreply@` style address.
        """
        match key.projection:
            case GraphProjection.COMMUNICATION:
                rows = await self.session.execute(
                    _COMMUNICATION_SQL,
                    {
                        "has_selector": RelationshipType.HAS_SELECTOR.name,
                        "emailed": RelationshipType.EMAILED.name,
                        "dataset_id": key.dataset_id,
                    },
                )
        edges = [GraphEdge(src_id=src, dst_id=dst, weight=float(weight)) for src, dst, weight in rows.all()]
        if not exclude_role_addresses:
            return edges
        role_ids = await self._role_selector_ids({node for e in edges for node in (e.src_id, e.dst_id)})
        return [e for e in edges if e.src_id not in role_ids and e.dst_id not in role_ids]

    async def copied_together_edges(
        self, *, key: GraphMetricsKey, max_recipients: int = 50, exclude_role_addresses: bool = True
    ) -> list[GraphEdge]:
        """Undirected pairs copied on the same emails (selectors rolled up to their sole owner).

        Args:
            key: Projection + dataset.
            max_recipients: Emails with more To / Cc recipients than this add nothing.
            exclude_role_addresses: Drop pairs touching an unowned `info@` / `noreply@` style address.
        """
        rows = await self.session.execute(
            _COPIED_TOGETHER_SQL,
            {
                "has_selector": RelationshipType.HAS_SELECTOR.name,
                "email": SelectorType.EMAIL.name,
                "dataset_id": key.dataset_id,
                "max_recipients": max_recipients,
            },
        )
        edges = [GraphEdge(src_id=a, dst_id=b, weight=float(weight)) for a, b, weight in rows.all()]
        if not exclude_role_addresses:
            return edges
        role_ids = await self._role_selector_ids({node for e in edges for node in (e.src_id, e.dst_id)})
        return [e for e in edges if e.src_id not in role_ids and e.dst_id not in role_ids]

    async def changes_since(self, *, dataset_id: str, since: datetime) -> int:
        """Relationships added or changed in the dataset after `since` (what a recompute would pick up)."""
        return (
            await self.session.execute(
                select(func.count()).where(
                    EntityRelationshipTable.dataset_ids.contains([dataset_id]),
                    EntityRelationshipTable.date_updated > since,
                )
            )
        ).scalar_one()

    async def saved_group_members(self, *, dataset_id: str) -> dict[str, list[str]]:
        """Group id -> member ids, for the groups analysts saved (`analyst_set`) in this dataset."""
        rows = await self.session.execute(
            select(EntityRelationshipTable.dst_entity_id, EntityRelationshipTable.src_entity_id)
            .join(GroupTable, GroupTable.entity_id == EntityRelationshipTable.dst_entity_id)
            .where(
                GroupTable.dataset_ids.contains([dataset_id]),
                GroupTable.kind == GroupKind.ANALYST_SET,
                EntityRelationshipTable.relationship_type == RelationshipType.MEMBER_OF,
            )
            .order_by(GroupTable.date_created)
        )
        members: dict[str, list[str]] = defaultdict(list)
        for group_id, member_id in rows.all():
            members[group_id].append(member_id)
        return dict(members)

    async def _role_selector_ids(self, entity_ids: set[str]) -> set[str]:
        rows = await self.session.execute(
            select(EntityTable.id, EntityTable.display_name).where(
                any_of(EntityTable.id, entity_ids), EntityTable.entity_type == EntityType.SELECTOR
            )
        )
        return {entity_id for entity_id, name in rows.all() if "@" in name and is_role_address(name)}

    async def replace_metrics(self, *, key: GraphMetricsKey, metrics: dict[str, NodeMetrics]) -> int:
        """Drop the key's previous results, then write this run's. Returns entities written."""
        metric = EntityGraphMetricTable
        await self.session.execute(delete(metric).where(*_of_key(key)))
        items = list(metrics.items())
        for start in range(0, len(items), _WRITE_CHUNK):
            await self.session.execute(
                insert(metric),
                [
                    {
                        "entity_id": entity_id,
                        "dataset_id": key.dataset_id,
                        "projection": str(key.projection),
                        "metrics": {
                            **m.model_dump(mode="json", by_alias=False),
                            "links": [list(link) for link in m.links],
                        },
                    }
                    for entity_id, m in items[start : start + _WRITE_CHUNK]
                ],
            )
        return len(items)

    async def _nodes(  # noqa: ANN002
        self, key: GraphMetricsKey, *where, limit: int | None = None, links: bool = True
    ) -> list[OverviewNode]:
        """Nodes with stored metrics; with `limit`, only the most important (highest PageRank).

        `links=False` leaves out each node's link list, the bulk of its stored metrics.
        """
        metric = EntityGraphMetricTable
        metrics = metric.metrics
        joined = EntityTable.__table__.join(
            metric.__table__, (metric.entity_id == EntityTable.id) & and_(*_of_key(key))
        )
        if limit is not None:
            top = (
                select(EntityTable.id)
                .select_from(joined)
                .where(*where)
                .order_by(metrics["pagerank"].as_float().desc())
                .limit(limit)
            )
            where = (EntityTable.id.in_(top.scalar_subquery()),)
        rows = await self.session.execute(
            select(
                EntityTable.id,
                EntityTable.entity_type,
                EntityTable.display_name,
                EntityTable.is_verified,
                select(SelectorTable.selector_type)
                .where(SelectorTable.entity_id == EntityTable.id)
                .limit(1)
                .scalar_subquery(),
                metrics if links else metrics.op("-", return_type=JSONB)(literal("links")),
            )
            .select_from(joined)
            .where(*where)
        )
        return [
            OverviewNode(
                id=entity_id,
                entity_type=entity_type.value,
                display_name=name,
                is_verified=verified,
                selector_type=selector_type,
                metrics=NodeMetrics.model_validate(metrics),
            )
            for entity_id, entity_type, name, verified, selector_type, metrics in rows.all()
        ]

    async def _links_from_projection(
        self, key: GraphMetricsKey, node_ids: set[str]
    ) -> dict[str, list[tuple[str, float, float]]]:
        """`NodeMetrics.links` for these nodes, read from the live projection (reads the whole graph)."""
        weights: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))
        for edge in await self.projection_edges(key=key):
            if edge.src_id in node_ids:
                weights[edge.src_id][edge.dst_id][0] += edge.weight
            if edge.dst_id in node_ids:
                weights[edge.dst_id][edge.src_id][1] += edge.weight
        return {node: [(other, to, frm) for other, (to, frm) in others.items()] for node, others in weights.items()}

    async def community_summary(self, key: GraphMetricsKey) -> dict:
        """Communities and the links between them, from every node and edge (run once per graph-analytics run)."""
        nodes = await self._nodes(key)
        community_of = {n.id: n.metrics.community for n in nodes}
        edges = [
            e for e in await self.projection_edges(key=key) if e.src_id in community_of and e.dst_id in community_of
        ]
        outliers = sorted(
            (n for n in nodes if n.metrics.anomaly_score >= _OUTLIER_SCORE), key=lambda n: -n.metrics.anomaly_score
        )[:_OUTLIERS_KEPT]
        return {
            "communities": [c.model_dump(mode="json") for c in _community_summaries(nodes, edges, community_of)],
            "community_edges": [c.model_dump(mode="json") for c in _community_edges(edges, community_of)],
            "outliers": [n.model_dump(mode="json") for n in outliers],
        }

    async def overview(self, params: GraphOverviewParameters, *, summary: dict | None = None) -> GraphOverview:
        """The communities and their links; with `params.community`, also its members, edges and outside neighbours.

        `summary` is what the latest run stored (`community_summary`); without it (a run from before it was
        stored) it is computed, which reads the whole graph.
        """
        key = GraphMetricsKey(projection=params.projection, dataset_id=params.dataset_id)
        summary = summary or await self.community_summary(key)
        overview = GraphOverview(
            dataset_id=params.dataset_id,
            projection=params.projection,
            communities=summary["communities"],
            community_edges=summary["community_edges"],
            outliers=summary.get("outliers", []),
        )
        if params.community is None:
            return overview
        metric = EntityGraphMetricTable
        in_community = [metric.metrics["community"].astext == str(params.community)]
        if not params.include_peripheral:
            in_community.append(metric.metrics.contains({"is_peripheral": False}))
        members = await self._nodes(key, *in_community, limit=_MEMBERS_DRAWN)
        overview.member_count = len(members)
        if len(members) == _MEMBERS_DRAWN:
            overview.member_count = (
                await self.session.execute(select(func.count()).select_from(metric).where(*_of_key(key), *in_community))
            ).scalar_one()
        member_ids = {n.id for n in members}
        if members and not any(n.metrics.links for n in members):  # a run from before links were stored
            links = await self._links_from_projection(key, member_ids)
        else:
            links = {n.id: n.metrics.links for n in members}
        edges: list[tuple[float, str, str]] = []
        outside_weight: dict[str, float] = defaultdict(float)
        for node in members:
            for other, weight_to, weight_from in links.get(node.id, []):
                if other in member_ids:
                    if weight_to >= params.min_weight:  # each internal edge once, from its source
                        edges.append((weight_to, node.id, other))
                    continue
                if weight_to >= params.min_weight:
                    edges.append((weight_to, node.id, other))
                    outside_weight[other] += weight_to
                if weight_from >= params.min_weight:
                    edges.append((weight_from, other, node.id))
                    outside_weight[other] += weight_from
        outside_ids = set(sorted(outside_weight, key=lambda o: -outside_weight[o])[:_OUTSIDE_DRAWN])
        outside = [
            n.model_copy(update={"is_outside": True})
            for n in (await self._nodes(key, any_of(EntityTable.id, outside_ids), links=False) if outside_ids else [])
            if params.include_peripheral or not n.metrics.is_peripheral
        ]
        kept = member_ids | {n.id for n in outside}
        overview.nodes = [*members, *outside]
        heaviest = heapq.nlargest(_EDGES_DRAWN, (e for e in edges if e[1] in kept and e[2] in kept))
        overview.edges = [OverviewEdge(src_id=src, dst_id=dst, weight=weight) for weight, src, dst in heaviest]
        return overview


def _community_summaries(
    nodes: list[OverviewNode], edges: list[GraphEdge], community_of: dict[str, int]
) -> list[CommunitySummary]:
    members: dict[int, list[OverviewNode]] = defaultdict(list)
    for node in nodes:
        members[node.metrics.community].append(node)
    internal: dict[int, float] = defaultdict(float)
    for edge in edges:
        if community_of[edge.src_id] == community_of[edge.dst_id]:
            internal[community_of[edge.src_id]] += edge.weight
    summaries = []
    for community, group in sorted(members.items()):
        ranked = sorted(group, key=lambda n: -n.metrics.pagerank)
        summaries.append(
            CommunitySummary(
                community=community,
                parent_community=group[0].metrics.parent_community,
                size=len(group),
                core_size=sum(not n.metrics.is_peripheral for n in group),
                top_members=[entity_label(n.display_name) for n in ranked[:_TOP_MEMBERS]],
                internal_weight=internal[community],
                x=sum(n.metrics.x for n in group) / len(group),
                y=sum(n.metrics.y for n in group) / len(group),
            )
        )
    return summaries


def _community_edges(edges: list[GraphEdge], community_of: dict[str, int]) -> list[CommunityEdge]:
    weights: dict[tuple[int, int], float] = defaultdict(float)
    for edge in edges:
        a, b = sorted((community_of[edge.src_id], community_of[edge.dst_id]))
        if a != b:
            weights[(a, b)] += edge.weight
    return [CommunityEdge(src_community=a, dst_community=b, weight=w) for (a, b), w in sorted(weights.items())]
