from collections.abc import AsyncGenerator
from functools import partial
from typing import Annotated, Any

from fastapi import Depends
from fastapi.concurrency import run_in_threadpool
from loguru import logger

from cipher.schemas._base.common import ModelDevice
from cipher.utils.fastapi.batch import Batcher
from nerd.model import NerdModel
from nerd.schemas import EntitySpan
from nerd.settings import Settings

settings = Settings()


# Most single-text requests packed into one `infer_batch` call (which splits them by `max_batch_tokens`)
MAX_BATCH_TEXTS = 64


class AsyncNerdModel(NerdModel):
    """`NerdModel` for a service: concurrent single-text requests share packed forward passes."""

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self._batchers: dict[float, Batcher[str, list[EntitySpan]]] = {}

    async def infer_async(self, text: str, threshold: float = 0.5) -> list[EntitySpan]:
        """Entity spans for one text, batched with other callers' texts (same threshold) in a worker thread."""
        if threshold not in self._batchers:
            self._batchers[threshold] = Batcher(
                partial(self.infer_batch, threshold=threshold), max_batch_size=MAX_BATCH_TEXTS
            )
        return await self._batchers[threshold](text)

    async def infer_batch_async(self, texts: list[str], threshold: float = 0.5) -> list[list[EntitySpan]]:
        """Packed multi-text inference off the event loop."""
        return await run_in_threadpool(self.infer_batch, texts, threshold)


async def nerd_model() -> AsyncGenerator[AsyncNerdModel]:
    """Lifespan dependency: load the nerd model once at startup, unload it at shutdown."""
    model = AsyncNerdModel(
        model_dir=settings.resolved_model_dir,
        device=settings.model_device or ModelDevice.CPU,
        aggregation_strategy=settings.aggregation_strategy,
        dtype=settings.model_dtype,
        max_batch_tokens=settings.max_batch_tokens,
    )
    logger.info("✅ nerd model ready.")
    yield model
    model.unload()
    logger.info("🛑 App shutdown. Cleaning up nerd model.")


NerdModelDep = Annotated[AsyncNerdModel, Depends(nerd_model, scope="lifespan")]
