"""Where matching a person's faces starts from: the average of their verified faces and a few varied ones.

One reference photo misses most photos of a person taken at another angle, light or age. The average of
every face an analyst verified sits in the middle of all of them, and a handful of varied verified faces
catches the unusual ones the average is too far from. The most typical face doubles as the suggested
primary photo.
"""

import numpy as np

SUGGESTED_REPRESENTATIVE_COUNT = 5
SUGGESTED_REPRESENTATIVE_MIN_QUALITY = 0.5
PRIMARY_SUGGESTION_MARGIN = 0.05


def average_face(embeddings: np.ndarray) -> np.ndarray:
    """Unit-length mean of unit-length face embeddings (rows)."""
    mean = embeddings.mean(axis=0)
    return mean / np.linalg.norm(mean)


def pick_varied_faces(
    embeddings: np.ndarray,
    qualities: np.ndarray,
    *,
    count: int = SUGGESTED_REPRESENTATIVE_COUNT,
    min_quality: float = SUGGESTED_REPRESENTATIVE_MIN_QUALITY,
) -> list[int]:
    """Row indexes of up to `count` faces: the most typical first, then each next the least like those picked.

    Args:
        embeddings: One unit-length embedding per row, all of one person.
        qualities: Face quality per row; faces under `min_quality` are skipped unless none clear it.
        count: How many faces to pick.
        min_quality: Quality floor so a blurry face is never suggested.

    Returns:
        Indexes into `embeddings`, most typical (closest to the average) first.
    """
    pool = np.flatnonzero(qualities >= min_quality)
    if pool.size == 0:
        pool = np.arange(len(embeddings))
    candidates = embeddings[pool]
    picked = [int(np.argmax(candidates @ average_face(embeddings)))]
    while len(picked) < min(count, pool.size):
        closeness = (candidates @ candidates[picked].T).max(axis=1)
        closeness[picked] = np.inf
        picked.append(int(np.argmin(closeness)))
    return [int(pool[i]) for i in picked]
