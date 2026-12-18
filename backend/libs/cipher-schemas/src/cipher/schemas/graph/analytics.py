"""Whole-graph analytics: projections, per-node results and the overview the UI draws (docs/entities.md §4)."""

from datetime import datetime

from pydantic import Field

from cipher.schemas._base.base import BaseModel, StrEnum
from cipher.schemas.graph.ontology import GraphNodeType, SelectorType

GRAPH_ANALYTICS_RUN = "graph_analytics"


class GraphProjection(StrEnum):
    """A single-purpose graph derived from the stored one for an analysis."""

    COMMUNICATION = "communication"
    """Actors (selectors rolled up to their sole owner) joined by `emailed`, weight = emails sent."""


class GraphEdge(BaseModel):
    """One edge of a projection, as fed to the analytics."""

    src_id: str
    dst_id: str
    weight: float = Field(default=1.0)


class NodeMetrics(BaseModel):
    """What `graph-analytics` computed for one node of one projection."""

    community: int
    parent_community: int = Field(default=0, description="Community of the community: the coarser level")
    is_peripheral: bool = Field(
        default=False, description="Exactly one contact; left out of community detection and outliers"
    )
    pagerank: float
    betweenness: float
    coreness: int
    degree_in: int
    degree_out: int
    weight_in: float
    weight_out: float
    x: float
    y: float
    anomaly_score: float = Field(default=0.0, description="0 = typical, 1 = most unusual of the non-peripheral nodes")
    anomaly_reasons: list[str] = Field(default_factory=list, description="Features furthest from typical")
    fixed_group_id: str | None = Field(
        default=None, description="The saved group that put this node in its community (an analyst's choice)"
    )
    links: list[tuple[str, float, float]] = Field(
        default_factory=list,
        exclude=True,
        description="(neighbour id, weight to it, weight from it): stored so one community's edges load without "
        "recomputing the projection; never sent",
    )


class GraphMetricsKey(BaseModel):
    """Where a run's results are filed (`entity_graph_metric`: dataset + projection)."""

    projection: GraphProjection
    dataset_id: str = Field(description="Dataset this belongs to")

    @property
    def key(self) -> str:
        """The `"<projection>:<dataset id>"` label of these results (the Neo4j node property)."""
        return f"{self.projection}:{self.dataset_id}"


class OverviewNode(BaseModel):
    """A node of the whole-dataset view, with its stored position and metrics."""

    id: str = Field(description="Unique identifier")
    entity_type: GraphNodeType
    display_name: str | None = Field(default=None, description="None for a person nobody has named yet")
    is_verified: bool = False
    selector_type: SelectorType | None = Field(default=None, description="Only for selector nodes")
    is_outside: bool = Field(
        default=False, description="A neighbour in another community, sent so a community's links out can be named"
    )
    metrics: NodeMetrics


class OverviewEdge(BaseModel):
    src_id: str
    dst_id: str
    weight: float


class CommunitySummary(BaseModel):
    """One community: its size and its most central members (for naming it)."""

    community: int
    parent_community: int
    size: int
    core_size: int = Field(default=0, description="Members with two or more contacts")
    top_members: list[str] = Field(default_factory=list, description="Display names, most central first")
    internal_weight: float
    x: float
    y: float


class CommunityEdge(BaseModel):
    src_community: int
    dst_community: int
    weight: float


class GraphOverviewParameters(BaseModel):
    dataset_id: str = Field(description="Dataset this belongs to")
    projection: GraphProjection = Field(default=GraphProjection.COMMUNICATION)
    community: int | None = Field(default=None, description="Only this community's nodes and edges")
    include_peripheral: bool = Field(default=False, description="Also return one-contact nodes")
    min_weight: float = Field(default=1.0, description="Drop edges lighter than this")


class GraphOverview(BaseModel):
    """Stored results of the latest `graph-analytics` run for one dataset + projection.

    Without `community`: the communities and the links between them only (`nodes` / `edges` empty), so
    the view opens in milliseconds at any size. With `community`: also its members, their edges, and
    their neighbours elsewhere (`is_outside`). A large community draws only its most important members
    (`member_count` says how many it has) and the outside neighbours it emails most.
    """

    dataset_id: str = Field(description="Dataset this belongs to")
    projection: GraphProjection
    date_computed: datetime | None = Field(default=None)
    changes_since: int = Field(
        default=0, description="Relationships added or changed in the dataset since it was computed"
    )
    pending_run_status: str | None = Field(
        default=None, description="`queued` / `running` while a recompute is waiting or under way"
    )
    nodes: list[OverviewNode] = Field(default_factory=list)
    edges: list[OverviewEdge] = Field(default_factory=list)
    member_count: int = Field(default=0, description="Members of the opened community, drawn or not")
    communities: list[CommunitySummary] = Field(default_factory=list)
    community_edges: list[CommunityEdge] = Field(default_factory=list)
    outliers: list[OverviewNode] = Field(
        default_factory=list, description="The dataset's strongest outliers (score >= 0.8, at most 200), any community"
    )
