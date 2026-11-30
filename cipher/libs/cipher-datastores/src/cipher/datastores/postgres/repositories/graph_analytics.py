"""Projections out of `entity_relationship` and `graph-analytics` results back onto `entity.graph_metrics`."""

from collections import defaultdict
from datetime import datetime

from sqlalchemy import bindparam, func, select, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import String

from cipher.datastores.postgres.tables.entity import EntityTable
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
from cipher.schemas.graph.group import GroupKind
from cipher.schemas.graph.ontology import EntityType, RelationshipType, SelectorType

_WRITE_CHUNK = 5000
_TOP_MEMBERS = 3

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
    WHERE r.relationship_type = :emailed AND r.dataset_id = :dataset_id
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
        WHERE m.dataset_id = :dataset_id AND m.selector_type = :email AND m.entity_id IS NOT NULL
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


class PostgresGraphAnalyticsRepository:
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
                    EntityRelationshipTable.dataset_id == dataset_id, EntityRelationshipTable.date_updated > since
                )
            )
        ).scalar_one()

    async def saved_group_members(self, *, dataset_id: str) -> dict[str, list[str]]:
        """Group id -> member ids, for the groups analysts saved (`analyst_set`) in this dataset."""
        rows = await self.session.execute(
            select(EntityRelationshipTable.dst_entity_id, EntityRelationshipTable.src_entity_id)
            .join(GroupTable, GroupTable.entity_id == EntityRelationshipTable.dst_entity_id)
            .where(
                GroupTable.dataset_id == dataset_id,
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
        """Drop the key's previous results everywhere, then write this run's. Returns entities written."""
        await self.session.execute(
            text(
                "UPDATE entity SET graph_metrics = graph_metrics - CAST(:key AS text), date_updated = now() "
                "WHERE graph_metrics ? CAST(:key AS text)"
            ),
            {"key": key.key},
        )
        write = text(
            """
            UPDATE entity e SET graph_metrics = e.graph_metrics || jsonb_build_object(CAST(:key AS text), v.value),
                                date_updated = now()
            FROM unnest(:ids, :values) AS v(id, value)
            WHERE e.id = v.id
            """
        ).bindparams(bindparam("ids", type_=ARRAY(String)), bindparam("values", type_=ARRAY(JSONB)))
        items = list(metrics.items())
        written = 0
        for start in range(0, len(items), _WRITE_CHUNK):
            chunk = items[start : start + _WRITE_CHUNK]
            result = await self.session.execute(
                write,
                {
                    "key": key.key,
                    "ids": [entity_id for entity_id, _ in chunk],
                    "values": [m.model_dump(mode="json", by_alias=False) for _, m in chunk],
                },
            )
            written += result.rowcount
        await self.session.commit()
        return written

    async def overview(self, params: GraphOverviewParameters) -> GraphOverview:
        """Stored nodes (optionally one community), their edges, and the community-level graph."""
        key = GraphMetricsKey(projection=params.projection, dataset_id=params.dataset_id)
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
                EntityTable.graph_metrics[key.key],
            ).where(EntityTable.graph_metrics.has_key(key.key))
        )
        all_nodes = [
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
        community_of = {n.id: n.metrics.community for n in all_nodes}
        edges = [
            e for e in await self.projection_edges(key=key) if e.src_id in community_of and e.dst_id in community_of
        ]
        nodes = [
            n
            for n in all_nodes
            if (params.community is None or n.metrics.community == params.community)
            and (params.include_peripheral or not n.metrics.is_peripheral)
        ]
        kept = {n.id for n in nodes}
        return GraphOverview(
            dataset_id=params.dataset_id,
            projection=params.projection,
            nodes=nodes,
            edges=[
                OverviewEdge(src_id=e.src_id, dst_id=e.dst_id, weight=e.weight)
                for e in edges
                if e.src_id in kept and e.dst_id in kept and e.weight >= params.min_weight
            ],
            communities=_community_summaries(all_nodes, edges, community_of),
            community_edges=_community_edges(edges, community_of),
        )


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
                top_members=[n.display_name for n in ranked[:_TOP_MEMBERS]],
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
