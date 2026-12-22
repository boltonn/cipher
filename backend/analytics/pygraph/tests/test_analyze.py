import itertools

from pygraph import AnalyzeConfig, analyze

from cipher.schemas.graph.analytics import GraphEdge


def _clique(prefix: str, size: int, weight: float = 5) -> list[GraphEdge]:
    names = [f"{prefix}{i}" for i in range(size)]
    return [GraphEdge(src_id=a, dst_id=b, weight=weight) for a, b in itertools.permutations(names, 2)]


def _two_groups_and_a_broadcaster() -> list[GraphEdge]:
    edges = _clique("a", 12) + _clique("b", 12)
    edges.append(GraphEdge(src_id="a0", dst_id="b0", weight=1))
    edges += [GraphEdge(src_id="news", dst_id=f"{g}{i}", weight=40) for g in "ab" for i in range(12)]
    return edges


def test_separates_two_groups():
    metrics = analyze(_clique("a", 12) + _clique("b", 12) + [GraphEdge(src_id="a0", dst_id="b0", weight=1)])
    assert len({metrics[f"a{i}"].community for i in range(12)}) == 1
    assert len({metrics[f"b{i}"].community for i in range(12)}) == 1
    assert metrics["a1"].community != metrics["b1"].community


def test_bridge_has_highest_betweenness():
    metrics = analyze(_clique("a", 12) + _clique("b", 12) + [GraphEdge(src_id="a0", dst_id="b0", weight=1)])
    top = max(metrics, key=lambda node: metrics[node].betweenness)
    assert top in {"a0", "b0"}


def test_broadcaster_is_the_outlier_with_reasons():
    metrics = analyze(_two_groups_and_a_broadcaster())
    assert max(metrics, key=lambda node: metrics[node].anomaly_score) == "news"
    assert "mostly sends, rarely receives" in metrics["news"].anomaly_reasons


def test_counts_layout_and_duplicates():
    edges = [
        GraphEdge(src_id="x", dst_id="y", weight=2),
        GraphEdge(src_id="x", dst_id="y", weight=3),
        GraphEdge(src_id="y", dst_id="y", weight=9),
    ]
    metrics = analyze(edges)
    assert set(metrics) == {"x", "y"}
    assert metrics["x"].weight_out == 5 and metrics["y"].weight_in == 5
    assert metrics["x"].degree_out == 1 and metrics["y"].degree_out == 0
    assert all(-1 <= m.x <= 1 and -1 <= m.y <= 1 for m in metrics.values())


def test_deterministic_and_empty():
    config = AnalyzeConfig(seed=3)
    edges = _two_groups_and_a_broadcaster()
    assert analyze(edges, config=config) == analyze(edges, config=config)
    assert analyze([]) == {}


def test_copied_together_splits_teams_a_hub_merges():
    """A manager emails everyone; the two teams only show in who is copied on the same emails."""
    teams = {"t": [f"t{i}" for i in range(8)], "u": [f"u{i}" for i in range(8)]}
    emailed = [GraphEdge(src_id="boss", dst_id=member, weight=10) for members in teams.values() for member in members]
    emailed += [GraphEdge(src_id=member, dst_id="boss", weight=3) for members in teams.values() for member in members]
    copied = [
        GraphEdge(src_id=a, dst_id=b, weight=4)
        for members in teams.values()
        for a, b in itertools.combinations(members, 2)
    ]
    metrics = analyze(emailed, copied_together=copied)
    assert len({metrics[m].community for m in teams["t"]}) == 1
    assert len({metrics[m].community for m in teams["u"]}) == 1
    assert metrics["t0"].community != metrics["u0"].community
    without = analyze(emailed, copied_together=copied, config=AnalyzeConfig(copied_together_weight=0))
    assert without["t0"].is_peripheral


def test_saved_group_stays_together():
    """Two cliques; a saved group spanning one member of each keeps those two in one community."""
    edges = _clique("a", 8) + _clique("b", 8) + [GraphEdge(src_id="a0", dst_id="b0", weight=1)]
    free = analyze(edges)
    assert free["a1"].community != free["b1"].community
    fixed = analyze(edges, config=AnalyzeConfig(fixed_groups={"g": ["a1", "b1"]}))
    assert fixed["a1"].community == fixed["b1"].community
    assert fixed["a1"].fixed_group_id == "g" and fixed["a2"].fixed_group_id is None


def test_a_large_graph_estimates_betweenness_from_sampled_start_nodes():
    edges = _clique("a", 12) + _clique("b", 12) + [GraphEdge(src_id="a0", dst_id="b0", weight=1)]
    metrics = analyze(edges, config=AnalyzeConfig(exact_betweenness_max_nodes=10, betweenness_sources=100))
    assert max(metrics, key=lambda node: metrics[node].betweenness) in {"a0", "b0"}
