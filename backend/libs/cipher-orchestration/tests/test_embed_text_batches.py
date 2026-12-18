"""embed-text feeds the model batches of similar-length spans, losing none."""

import asyncio

from cipher.orchestration.embed_text import _feed


def _spans(lengths: list[int]) -> list:
    return [
        (None, {"content": "x" * length, "start_offset": 0, "end_offset": length}, i)
        for i, length in enumerate(lengths)
    ]


def _drain(queue: asyncio.Queue) -> list[list]:
    batches = []
    while not queue.empty():
        batches.append(queue.get_nowait())
    return batches


def test_full_batches_go_out_sorted_and_the_rest_waits():
    queue: asyncio.Queue = asyncio.Queue()
    left = asyncio.run(_feed(queue, _spans([50, 3, 40, 10, 7]), embed_batch_size=2, keep_partial=True))

    batches = _drain(queue)
    assert [[len(span["content"]) for _, span, _ in batch] for batch in batches] == [[3, 7], [10, 40]]
    assert [len(span["content"]) for _, span, _ in left] == [50]


def test_the_last_feed_sends_everything():
    queue: asyncio.Queue = asyncio.Queue()
    left = asyncio.run(_feed(queue, _spans([5, 1, 9]), embed_batch_size=2, keep_partial=False))

    assert left == []
    assert sorted(index for batch in _drain(queue) for _, _, index in batch) == [0, 1, 2]
