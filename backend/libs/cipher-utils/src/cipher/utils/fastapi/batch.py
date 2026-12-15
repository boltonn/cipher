"""Dynamic batching for model services: single-item calls are gathered into one batched call.

Decorate a method that takes a list and returns a list of the same length; callers pass one item
and await one result:

    class Model:
        @batch(max_batch_size=32, batch_wait_timeout_s=0.005)
        def _embed(self, tensors: list[torch.Tensor]) -> list[list[float]]: ...

        async def embed(self, tensor: torch.Tensor) -> list[float]:
            return await self._embed(tensor)

A batch runs once `max_batch_size` items are waiting or the oldest has waited `batch_wait_timeout_s`.
One batch runs at a time per instance, so a model sees a single call at a time. A plain `def` batch
function runs in a worker thread, so the event loop keeps taking requests (and gathering the next
batch) while the model computes; an `async def` one runs on the loop.
"""

import asyncio
import contextlib
import time
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from inspect import iscoroutinefunction
from typing import Any, Concatenate, Self, overload

type BatchFunction[T, R] = Callable[[list[T]], Sequence[R]] | Callable[[list[T]], Awaitable[Sequence[R]]]
type BatchMethod[S, T, R] = Callable[[S, list[T]], Sequence[R]] | Callable[[S, list[T]], Awaitable[Sequence[R]]]


@dataclass
class _Request[T, R]:
    item: T
    future: asyncio.Future[R]
    date_arrived: float = field(default_factory=time.monotonic)


class Batcher[T, R]:
    """Gathers single items into batches for `func` and hands each caller its own result."""

    def __init__(self, func: BatchFunction[T, R], *, max_batch_size: int = 10, batch_wait_timeout_s: float = 0.0):
        """Batch calls to `func`, a function from a list of items to a list of results of the same length.

        Args:
            func: Runs one batch. A plain function runs in a worker thread; a coroutine function on the loop.
            max_batch_size: Most items in one batch (>= 1).
            batch_wait_timeout_s: Longest the oldest waiting item waits for the batch to fill (>= 0).
        """
        if max_batch_size < 1:
            raise ValueError(f"max_batch_size must be >= 1, got {max_batch_size}")
        if batch_wait_timeout_s < 0:
            raise ValueError(f"batch_wait_timeout_s must be >= 0, got {batch_wait_timeout_s}")
        self.func = func
        self.max_batch_size = max_batch_size
        self.batch_wait_timeout_s = batch_wait_timeout_s
        self._is_async = iscoroutinefunction(func)
        self._pending: deque[_Request[T, R]] = deque()
        self._arrived: asyncio.Event | None = None
        self._worker: asyncio.Task[None] | None = None

    async def __call__(self, item: T) -> R:
        """Queue `item`, then wait for its result from the batch it lands in."""
        loop = asyncio.get_running_loop()
        request = _Request[T, R](item=item, future=loop.create_future())
        self._pending.append(request)
        if self._worker is None or self._worker.done():
            self._arrived = asyncio.Event()
            self._worker = loop.create_task(self._work())
        elif self._arrived is not None:
            self._arrived.set()
        return await request.future

    async def _work(self) -> None:
        """Run batches while items are waiting; exit when none are left (the next call starts a new worker)."""
        while self._pending:
            await self._fill()
            batch = [self._pending.popleft() for _ in range(min(self.max_batch_size, len(self._pending)))]
            live = [request for request in batch if not request.future.done()]
            if live:
                await self._run(live)

    async def _fill(self) -> None:
        """Wait until a full batch is waiting or the oldest waiting item has waited long enough."""
        arrived = self._arrived
        deadline = self._pending[0].date_arrived + self.batch_wait_timeout_s
        while arrived is not None and len(self._pending) < self.max_batch_size:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            arrived.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(arrived.wait(), remaining)

    async def _call(self, items: list[T]) -> Sequence[R]:
        outcome = self.func(items) if self._is_async else await asyncio.to_thread(self.func, items)
        return await outcome if isinstance(outcome, Awaitable) else outcome

    async def _run(self, batch: list[_Request[T, R]]) -> None:
        try:
            results = await self._call([request.item for request in batch])
            if len(results) != len(batch):
                raise ValueError(f"Batch function returned {len(results)} results for {len(batch)} items")
        except Exception as error:  # noqa: BLE001 -- every caller in the batch gets the failure
            for request in batch:
                if not request.future.done():
                    request.future.set_exception(error)
            return
        for request, result in zip(batch, results, strict=True):
            if not request.future.done():
                request.future.set_result(result)


class Workers[S]:
    """CPU-stage worker threads, each call borrowing one of a few pre-made copies of state that isn't thread-safe.

    For preprocessing that needs such state (a fast tokenizer raises "Already borrowed" when shared across
    threads): the copies are made once, up front, and at most `len(states)` calls run at a time.
    """

    def __init__(self, states: list[S]):
        """Run calls with one of `states` each (one per concurrent call)."""
        if not states:
            raise ValueError("Workers needs at least one state")
        self._idle: asyncio.Queue[S] = asyncio.Queue()
        for state in states:
            self._idle.put_nowait(state)

    async def run[**P, V](self, func: Callable[Concatenate[S, P], V], *args: P.args, **kwargs: P.kwargs) -> V:
        """Run `func(state, *args, **kwargs)` in a worker thread with a borrowed state."""
        state = await self._idle.get()
        try:
            return await asyncio.to_thread(func, state, *args, **kwargs)
        finally:
            self._idle.put_nowait(state)


class BatchedMethod[S, T, R]:
    """A method turned into a per-instance `Batcher` (what `@batch` makes)."""

    def __init__(self, method: BatchMethod[S, T, R], *, max_batch_size: int, batch_wait_timeout_s: float):
        self.method = method
        self.max_batch_size = max_batch_size
        self.batch_wait_timeout_s = batch_wait_timeout_s
        self._attribute = f"__batcher_{getattr(method, '__name__', 'method')}"

    def __set_name__(self, owner: type, name: str) -> None:
        """Key each instance's batcher by the attribute name."""
        self._attribute = f"__batcher_{name}"

    @overload
    def __get__(self, instance: None, owner: type | None = None) -> Self: ...

    @overload
    def __get__(self, instance: S, owner: type | None = None) -> Batcher[T, R]: ...

    def __get__(self, instance: S | None, owner: type | None = None) -> "Self | Batcher[T, R]":
        """The instance's batcher, created on first access."""
        if instance is None:
            return self
        state: dict[str, Any] = instance.__dict__
        batcher = state.get(self._attribute)
        if batcher is None:
            batcher = Batcher[T, R](
                partial(self.method, instance),
                max_batch_size=self.max_batch_size,
                batch_wait_timeout_s=self.batch_wait_timeout_s,
            )
            state[self._attribute] = batcher
        return batcher


def batch[S, T, R](
    *, max_batch_size: int = 10, batch_wait_timeout_s: float = 0.0
) -> Callable[[BatchMethod[S, T, R]], BatchedMethod[S, T, R]]:
    """Decorate a list-in, list-out method so callers pass one item and await one result. See the module docstring."""

    def decorate(method: BatchMethod[S, T, R]) -> BatchedMethod[S, T, R]:
        return BatchedMethod(method, max_batch_size=max_batch_size, batch_wait_timeout_s=batch_wait_timeout_s)

    return decorate
