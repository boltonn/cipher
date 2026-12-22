"""Edge list in, per-node metrics out: communities, centrality, layout and outliers in one pass."""

import random
from collections import defaultdict

import igraph as ig
import leidenalg
import numpy as np
from loguru import logger
from pydantic import Field
from scipy import sparse

from cipher.schemas._base.base import BaseModel
from cipher.schemas.graph.analytics import GraphEdge, NodeMetrics
from pygraph.embed import fastrp_embeddings
from pygraph.outliers import outlier_scores


class AnalyzeConfig(BaseModel):
    resolution: float = Field(default=1.0, gt=0, description="Leiden resolution: higher = smaller communities")
    parent_resolution: float = Field(default=0.25, gt=0, description="Resolution of the coarser level")
    embedding_dimension: int = Field(default=64, ge=8)
    exact_betweenness_max_nodes: int = Field(
        default=20_000, description="Above this, betweenness is estimated from a sample of start nodes"
    )
    betweenness_sources: int = Field(
        default=1_000,
        ge=100,
        description="Start nodes sampled for a large graph's betweenness (Enron: the top 50 agree 96% with 4x as many)",
    )
    layout_iterations: int = Field(default=500, ge=50)
    fixed_groups: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Group id -> node ids an analyst put together; they stay in one community "
        "and the rest of the graph clusters around them",
    )
    copied_together_weight: float = Field(
        default=1.0, ge=0, description="How much the copied-together layer counts next to direct email"
    )
    seed: int = Field(default=7)


def _collapse(edges: list[GraphEdge]) -> dict[tuple[str, str], float]:
    weights: dict[tuple[str, str], float] = defaultdict(float)
    for edge in edges:
        if edge.src_id != edge.dst_id and edge.weight > 0:
            weights[(edge.src_id, edge.dst_id)] += edge.weight
    return weights


def _undirected(directed: dict[tuple[str, str], float]) -> dict[tuple[str, str], float]:
    weights: dict[tuple[str, str], float] = defaultdict(float)
    for (src, dst), weight in directed.items():
        weights[(src, dst) if src < dst else (dst, src)] += weight
    return weights


def _ranked_membership(membership: list[int]) -> list[int]:
    """Renumber communities by size, largest = 0, so ids read as a ranking."""
    sizes: dict[int, int] = defaultdict(int)
    for community in membership:
        sizes[community] += 1
    order = {community: rank for rank, community in enumerate(sorted(sizes, key=lambda c: (-sizes[c], c)))}
    return [order[community] for community in membership]


def _leiden(graph: ig.Graph, *, resolution: float, seed: int) -> list[int]:
    return leidenalg.find_partition(
        graph,
        leidenalg.RBConfigurationVertexPartition,
        weights="weight",
        resolution_parameter=resolution,
        seed=seed,
    ).membership


def _multiplex_leiden(layers: list[ig.Graph], *, layer_weights: list[float], resolution: float, seed: int) -> list[int]:
    """One partition that fits every layer at once (each layer's modularity, weighted)."""
    if len(layers) == 1:
        return _leiden(layers[0], resolution=resolution, seed=seed)
    membership, _ = leidenalg.find_partition_multiplex(
        layers,
        leidenalg.RBConfigurationVertexPartition,
        layer_weights=layer_weights,
        weights="weight",
        resolution_parameter=resolution,
        seed=seed,
    )
    return membership


def _fixed_leiden(
    layers: list[ig.Graph],
    *,
    layer_weights: list[float],
    group_of: list[int | None],
    resolution: float,
    seed: int,
) -> list[int]:
    """Leiden starting from the analyst's groups as communities, which it may grow but not split."""
    initial, next_id = [], len({g for g in group_of if g is not None})
    for g in group_of:
        if g is None:
            initial.append(next_id)
            next_id += 1
        else:
            initial.append(g)
    partitions = [
        leidenalg.RBConfigurationVertexPartition(
            layer, initial_membership=initial, weights="weight", resolution_parameter=resolution
        )
        for layer in layers
    ]
    optimiser = leidenalg.Optimiser()
    optimiser.set_rng_seed(seed)
    optimiser.optimise_partition_multiplex(
        partitions, layer_weights=layer_weights, is_membership_fixed=[g is not None for g in group_of]
    )
    return partitions[0].membership


def _communities(
    graph: ig.Graph,
    *,
    layers: list[ig.Graph],
    layer_weights: list[float],
    peripheral: list[bool],
    group_of: list[int | None],
    config: AnalyzeConfig,
) -> tuple[list[int], list[int]]:
    """Leiden over the nodes with two or more contacts; a one-contact node joins its contact's community.

    Otherwise every address that only ever wrote to one busy mailbox lands in that mailbox's
    community, and one community swallows most of the graph. With several layers (direct
    email, copied together) the partition is fitted to all of them; `graph` is their sum.
    """
    core = [v for v in range(graph.vcount()) if not peripheral[v]] or list(range(graph.vcount()))
    core_layers = [layer.induced_subgraph(core) for layer in layers]
    core_groups = [group_of[v] for v in core]
    core_membership = (
        _fixed_leiden(
            core_layers,
            layer_weights=layer_weights,
            group_of=core_groups,
            resolution=config.resolution,
            seed=config.seed,
        )
        if any(g is not None for g in core_groups)
        else _multiplex_leiden(core_layers, layer_weights=layer_weights, resolution=config.resolution, seed=config.seed)
    )
    membership = [-1] * graph.vcount()
    for v, community in zip(core, core_membership, strict=True):
        membership[v] = community
    next_id = max(core_membership, default=-1) + 1
    group_community = {group_of[v]: membership[v] for v in core if group_of[v] is not None}
    for v in range(graph.vcount()):
        if membership[v] >= 0:
            continue
        if group_of[v] in group_community:  # a one-contact member goes where its group is
            membership[v] = group_community[group_of[v]]
            continue
        contact = graph.neighbors(v)[0]
        if membership[contact] < 0:
            membership[contact], next_id = next_id, next_id + 1
        membership[v] = membership[contact]
    membership = _ranked_membership(membership)

    aggregate = graph.copy()
    aggregate.contract_vertices(membership, combine_attrs="ignore")
    aggregate.simplify(combine_edges={"weight": "sum"}, loops=False)
    parent_of = _ranked_membership(_leiden(aggregate, resolution=config.parent_resolution, seed=config.seed))
    return membership, [parent_of[community] for community in membership]


def _layout(graph: ig.Graph, *, config: AnalyzeConfig) -> np.ndarray:
    weights = [1 + np.log1p(w) for w in graph.es["weight"]] if graph.ecount() else None
    ig.set_random_number_generator(random.Random(config.seed))
    try:
        layout = graph.layout_fruchterman_reingold(weights=weights, niter=config.layout_iterations, grid="auto")
    finally:
        ig.set_random_number_generator(random)
    coords = np.array(layout.coords, dtype=float)
    if not len(coords):
        return coords.reshape(0, 2)
    coords -= coords.mean(axis=0)
    scale = np.abs(coords).max()
    return coords / scale if scale > 0 else coords


def _layout_core(graph: ig.Graph, *, peripheral: list[bool], config: AnalyzeConfig) -> np.ndarray:
    """Lay out the nodes with two or more contacts; ring each one-contact node closely around its contact.

    Laying out every one-contact address too would squeeze the part worth reading into a corner.
    """
    core = [v for v in range(graph.vcount()) if not peripheral[v]] or list(range(graph.vcount()))
    coords = np.zeros((graph.vcount(), 2))
    coords[core] = _layout(graph.induced_subgraph(core), config=config)
    rng = np.random.default_rng(config.seed)
    leaf_radius = 0.02 if len(core) > 1 else 0.5
    for v in range(graph.vcount()):
        if peripheral[v] and len(core) < graph.vcount():
            angle = rng.uniform(0, 2 * np.pi)
            coords[v] = coords[graph.neighbors(v)[0]] + leaf_radius * np.array([np.cos(angle), np.sin(angle)])
    return coords


def _graph(n: int, weights: dict[tuple[int, int], float], *, directed: bool = False) -> ig.Graph:
    graph = ig.Graph(n=n, edges=list(weights), directed=directed)
    graph.es["weight"] = list(weights.values())
    return graph


def analyze(
    edges: list[GraphEdge],
    *,
    copied_together: list[GraphEdge] | None = None,
    config: AnalyzeConfig | None = None,
) -> dict[str, NodeMetrics]:
    """Compute every node's metrics for one projection.

    Directed edges drive PageRank and in/out counts. Communities are fitted to both layers
    (direct email and, when given, being copied on the same emails); betweenness, coreness,
    layout and embeddings use their weighted sum, undirected.

    Args:
        edges: Directed, weighted edges; duplicates are summed and self-loops dropped.
        copied_together: Undirected pairs weighted by how often (and on how small) emails they share.
        config: Algorithm settings.

    Returns:
        Metrics keyed by node id (every id that appears on a kept edge).
    """
    config = config or AnalyzeConfig()
    directed_weights = _collapse(edges)
    copied_weights = _undirected(_collapse(copied_together or [])) if config.copied_together_weight > 0 else {}
    if not directed_weights and not copied_weights:
        return {}
    node_ids = sorted({node for pair in [*directed_weights, *copied_weights] for node in pair})
    index = {node: i for i, node in enumerate(node_ids)}
    n = len(node_ids)

    def indexed(weights: dict[tuple[str, str], float]) -> dict[tuple[int, int], float]:
        return {(index[a], index[b]): w for (a, b), w in weights.items()}

    emailed_weights = _undirected(directed_weights)
    undirected_weights: dict[tuple[str, str], float] = defaultdict(float, emailed_weights)
    for pair, weight in copied_weights.items():
        undirected_weights[pair] += config.copied_together_weight * weight
    directed = _graph(n, indexed(directed_weights), directed=True)
    undirected = _graph(n, indexed(undirected_weights))
    layers = [_graph(n, indexed(emailed_weights))]
    layer_weights = [1.0]
    if copied_weights:
        layers.append(_graph(n, indexed(copied_weights)))
        layer_weights.append(config.copied_together_weight)
    logger.info(
        f"Analyzing {n} nodes, {len(directed_weights)} directed email edges, {len(copied_weights)} copied-together pairs"
    )

    peripheral = [degree == 1 for degree in undirected.degree()]
    group_ids = list(config.fixed_groups)
    fixed_group: list[str | None] = [None] * n
    for group_id in group_ids:  # a node in several groups keeps the first
        for node in config.fixed_groups[group_id]:
            if node in index and fixed_group[index[node]] is None:
                fixed_group[index[node]] = group_id
    group_of = [group_ids.index(g) if g is not None else None for g in fixed_group]
    community, parent_community = _communities(
        undirected,
        layers=layers,
        layer_weights=layer_weights,
        peripheral=peripheral,
        group_of=group_of,
        config=config,
    )
    pagerank = directed.pagerank(weights="weight", directed=True)
    distances = [1 / w for w in undirected.es["weight"]]
    # weighted distances are 1/weight, so a hop cutoff limits nothing: a large graph samples start nodes instead
    sources = (
        None
        if n <= config.exact_betweenness_max_nodes
        else random.Random(config.seed).sample(range(n), min(n, config.betweenness_sources))
    )
    betweenness = np.array(undirected.betweenness(weights=distances, sources=sources), dtype=float)
    if betweenness.max() > 0:
        betweenness /= betweenness.max()
    coreness = undirected.coreness()
    degree_in = directed.indegree()
    degree_out = directed.outdegree()
    weight_in = directed.strength(mode="in", weights="weight")
    weight_out = directed.strength(mode="out", weights="weight")
    clustering = np.nan_to_num(np.array(undirected.transitivity_local_undirected(mode="zero"), dtype=float))
    coords = _layout_core(undirected, peripheral=peripheral, config=config)

    rows, cols = zip(*undirected_weights, strict=True)
    values = list(undirected_weights.values())
    adjacency = sparse.coo_matrix(
        (
            values + values,
            ([index[r] for r in rows] + [index[c] for c in cols], [index[c] for c in cols] + [index[r] for r in rows]),
        ),
        shape=(len(node_ids), len(node_ids)),
    ).tocsr()
    embedding = fastrp_embeddings(adjacency, dimension=config.embedding_dimension, seed=config.seed)

    weight_in_arr, weight_out_arr = np.array(weight_in), np.array(weight_out)
    total = weight_in_arr + weight_out_arr
    features = {
        "degree_in": np.log1p(degree_in),
        "degree_out": np.log1p(degree_out),
        "weight_in": np.log1p(weight_in_arr),
        "weight_out": np.log1p(weight_out_arr),
        "send_share": np.divide(weight_out_arr, total, out=np.zeros_like(total), where=total > 0),
        "coreness": np.array(coreness, dtype=float),
        "clustering": clustering,
        "betweenness": betweenness,
    }
    core = np.flatnonzero(~np.array(peripheral))
    core_anomaly, core_reasons = outlier_scores(
        {name: values[core] for name, values in features.items()}, embedding=embedding[core], seed=config.seed
    )
    anomaly = np.zeros(len(node_ids))
    anomaly[core] = core_anomaly
    reasons: list[list[str]] = [[] for _ in node_ids]
    for position, i in enumerate(core):
        reasons[i] = core_reasons[position]

    return {
        node: NodeMetrics(
            community=community[i],
            parent_community=parent_community[i],
            is_peripheral=peripheral[i],
            pagerank=pagerank[i],
            betweenness=float(betweenness[i]),
            coreness=coreness[i],
            degree_in=degree_in[i],
            degree_out=degree_out[i],
            weight_in=weight_in[i],
            weight_out=weight_out[i],
            x=float(coords[i, 0]),
            y=float(coords[i, 1]),
            anomaly_score=float(anomaly[i]),
            anomaly_reasons=reasons[i],
            fixed_group_id=fixed_group[i],
        )
        for node, i in index.items()
    }
