"""FastRP node embeddings (Chen et al. 2019): sparse random projection of the propagated adjacency."""

import numpy as np
from scipy import sparse


def fastrp_embeddings(
    adjacency: sparse.csr_matrix,
    *,
    dimension: int = 64,
    iteration_weights: tuple[float, ...] = (0.0, 1.0, 1.0, 0.5),
    normalization_strength: float = -0.5,
    seed: int = 7,
) -> np.ndarray:
    """Embed every node of a symmetric weighted adjacency matrix.

    Args:
        adjacency: Square, symmetric, non-negative weights.
        dimension: Embedding width.
        iteration_weights: Weight of each power of the transition matrix (index 0 = the node itself).
        normalization_strength: Degree exponent that tempers hub influence (negative downweights hubs).
        seed: Random projection seed.

    Returns:
        One L2-normalised row per node.
    """
    node_count = adjacency.shape[0]
    rng = np.random.default_rng(seed)
    density = 1 / 3
    projection = rng.choice(
        [np.sqrt(1 / density), 0.0, -np.sqrt(1 / density)],
        size=(node_count, dimension),
        p=[density / 2, 1 - density, density / 2],
    )
    degree = np.asarray(adjacency.sum(axis=1)).ravel()
    inverse_degree = np.divide(1.0, degree, out=np.zeros_like(degree), where=degree > 0)
    transition = sparse.diags(inverse_degree) @ adjacency
    tempered = np.power(degree, normalization_strength, out=np.zeros_like(degree), where=degree > 0)
    current = sparse.diags(tempered) @ projection

    embedding = iteration_weights[0] * current
    for weight in iteration_weights[1:]:
        current = transition @ current
        embedding = embedding + weight * current

    norms = np.linalg.norm(embedding, axis=1, keepdims=True)
    return np.divide(embedding, norms, out=np.zeros_like(embedding), where=norms > 0)
