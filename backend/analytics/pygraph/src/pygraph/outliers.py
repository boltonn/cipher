"""Structural outliers: isolation forest over per-node features, explained by the features furthest from typical."""

import numpy as np
from sklearn.ensemble import IsolationForest

MIN_NODES_FOR_OUTLIERS = 20
REASON_Z = 2.0
MAX_REASONS = 3

FEATURE_REASONS: dict[str, tuple[str, str]] = {
    "degree_in": ("received from many addresses", "received from few addresses"),
    "degree_out": ("sent to many addresses", "sent to few addresses"),
    "weight_in": ("received many emails", "received few emails"),
    "weight_out": ("sent many emails", "sent few emails"),
    "send_share": ("mostly sends, rarely receives", "mostly receives, rarely sends"),
    "coreness": ("deep in a dense core", "on the edge of the graph"),
    "clustering": ("contacts all know each other", "contacts don't know each other"),
    "betweenness": ("bridges otherwise separate groups", "bridges nothing"),
}
"""(high, low) plain-language reason per feature; only the high side is reported for hub-like features."""

_HIGH_ONLY = frozenset({"degree_in", "degree_out", "weight_in", "weight_out", "betweenness", "coreness"})


def outlier_scores(
    features: dict[str, np.ndarray], *, embedding: np.ndarray | None = None, seed: int = 7
) -> tuple[np.ndarray, list[list[str]]]:
    """Score each node 0 (typical) .. 1 (most unusual) and say why.

    Args:
        features: Named per-node structural features, each of length n.
        embedding: Optional per-node embedding rows appended to the features (not used for reasons).
        seed: Isolation forest seed.

    Returns:
        Scores and, per node, up to `MAX_REASONS` plain-language reasons.
    """
    names = list(features)
    matrix = np.column_stack([features[name] for name in names]).astype(float)
    node_count = matrix.shape[0]
    if node_count < MIN_NODES_FOR_OUTLIERS:
        return np.zeros(node_count), [[] for _ in range(node_count)]

    std = matrix.std(axis=0)
    zscores = np.divide(matrix - matrix.mean(axis=0), std, out=np.zeros_like(matrix), where=std > 0)
    model_input = zscores if embedding is None else np.hstack([zscores, embedding])
    forest = IsolationForest(n_estimators=200, random_state=seed).fit(model_input)
    raw = -forest.score_samples(model_input)
    span = raw.max() - raw.min()
    scores = (raw - raw.min()) / span if span > 0 else np.zeros(node_count)

    reasons: list[list[str]] = []
    for row in zscores:
        ranked = sorted(range(len(names)), key=lambda i: -abs(row[i]))
        picked = []
        for i in ranked:
            name, z = names[i], row[i]
            if abs(z) < REASON_Z or len(picked) == MAX_REASONS:
                break
            if z < 0 and name in _HIGH_ONLY:
                continue
            high, low = FEATURE_REASONS.get(name, (f"high {name}", f"low {name}"))
            picked.append(high if z > 0 else low)
        reasons.append(picked)
    return scores, reasons
