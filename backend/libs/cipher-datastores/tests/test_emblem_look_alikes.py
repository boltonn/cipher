from datetime import UTC, datetime

from cipher.datastores.postgres.repositories.emblem import look_alike_groups
from cipher.schemas.identity.emblem import Emblem


def _emblem(id: str, phash: str) -> Emblem:
    return Emblem(id=id, image_id=id, perceptual_hash=phash, date_created=datetime.now(tz=UTC))


def test_copies_of_one_mark_group_by_hash_or_embedding_and_others_stay_apart():
    emblems = [
        _emblem("a", "4487132b392b5b00"),
        _emblem("b", "4487132b392b5b01"),  # resized copy: 1 bit off
        _emblem("c", "ffffffff00000000"),  # same mark by embedding only
        _emblem("d", "0f0f0f0f0f0f0f0f"),  # a different mark
    ]
    vectors = ["[1, 0, 0]", None, "[0.99, 0.05, 0]", "[0, 1, 0]"]
    groups = look_alike_groups(emblems, vectors, min_similarity=0.9, max_hash_distance=6)
    assert sorted(sorted(group) for group in groups) == [[0, 1, 2], [3]]


def test_separated_emblems_group_only_among_themselves():
    emblems = [
        _emblem("a", "4487132b392b5b00"),
        _emblem("b", "4487132b392b5b01"),
        _emblem("c", "4487132b392b5b03"),
    ]
    emblems[1].look_alike_group = emblems[2].look_alike_group = "separated"
    groups = look_alike_groups(emblems, [None, None, None], min_similarity=0.9, max_hash_distance=6)
    assert sorted(sorted(group) for group in groups) == [[0], [1, 2]]
