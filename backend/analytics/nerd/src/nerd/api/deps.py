from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends
from fastapi.concurrency import run_in_threadpool
from loguru import logger

from cipher.schemas._base.common import ModelDevice
from nerd.model import NerdModel
from nerd.schemas import EntitySpan
from nerd.settings import Settings

settings = Settings()


class AsyncNerdModel(NerdModel):
    async def infer_async(self, text: str, threshold: float = 0.5) -> list[EntitySpan]:
        """Run the token-classification pipeline off the event loop (CPU/GPU bound)."""
        return await run_in_threadpool(self.infer, text, threshold)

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
