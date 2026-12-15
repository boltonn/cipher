import asyncio
import threading

import pytest

from cipher.utils.fastapi.batch import Batcher, batch


class Doubler:
    def __init__(self) -> None:
        self.batches: list[list[int]] = []
        self.threads: set[int] = set()

    @batch(max_batch_size=4, batch_wait_timeout_s=0.05)
    def double(self, items: list[int]) -> list[int]:
        self.batches.append(items)
        self.threads.add(threading.get_ident())
        return [item * 2 for item in items]

    @batch(max_batch_size=4, batch_wait_timeout_s=0.0)
    async def double_async(self, items: list[int]) -> list[int]:
        self.batches.append(items)
        return [item * 2 for item in items]


async def test_concurrent_calls_share_batches_in_order() -> None:
    model = Doubler()
    results = await asyncio.gather(*(model.double(item) for item in range(10)))
    assert results == [item * 2 for item in range(10)]
    assert [len(items) for items in model.batches] == [4, 4, 2]
    assert threading.get_ident() not in model.threads


async def test_lone_call_waits_at_most_the_timeout() -> None:
    model = Doubler()
    loop = asyncio.get_running_loop()
    start = loop.time()
    assert await model.double(3) == 6
    assert loop.time() - start < 0.5


async def test_async_function_runs_on_the_loop_with_zero_wait() -> None:
    model = Doubler()
    assert await asyncio.gather(*(model.double_async(item) for item in range(6))) == [0, 2, 4, 6, 8, 10]
    assert sum(len(items) for items in model.batches) == 6


async def test_each_instance_batches_alone() -> None:
    first, second = Doubler(), Doubler()
    await asyncio.gather(first.double(1), second.double(2))
    assert first.batches == [[1]]
    assert second.batches == [[2]]


async def test_failure_reaches_every_caller_and_next_batch_still_runs() -> None:
    calls = 0

    def flaky(items: list[int]) -> list[int]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("model fell over")
        return items

    batcher = Batcher(flaky, max_batch_size=8, batch_wait_timeout_s=0.01)
    outcomes = await asyncio.gather(batcher(1), batcher(2), return_exceptions=True)
    assert all(isinstance(outcome, RuntimeError) for outcome in outcomes)
    assert await batcher(3) == 3


async def test_wrong_result_count_is_an_error() -> None:
    batcher = Batcher(lambda items: items[:-1], max_batch_size=2, batch_wait_timeout_s=0.01)
    with pytest.raises(ValueError, match="returned 1 results for 2 items"):
        await asyncio.gather(batcher(1), batcher(2))


async def test_cancelled_caller_is_dropped_from_its_batch() -> None:
    seen: list[list[int]] = []

    async def record(items: list[int]) -> list[int]:
        seen.append(items)
        return items

    batcher = Batcher(record, max_batch_size=8, batch_wait_timeout_s=0.05)
    cancelled = asyncio.ensure_future(batcher(1))
    await asyncio.sleep(0)
    cancelled.cancel()
    assert await batcher(2) == 2
    assert seen == [[2]]


def test_settings_are_validated() -> None:
    with pytest.raises(ValueError):
        Batcher(lambda items: items, max_batch_size=0)
    with pytest.raises(ValueError):
        Batcher(lambda items: items, batch_wait_timeout_s=-1)
