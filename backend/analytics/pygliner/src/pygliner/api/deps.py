from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends
from loguru import logger

from cipher.schemas._base.common import ModelDevice
from pygliner.model import GlinerModel
from pygliner.settings import Settings

settings = Settings()


async def pygliner_model() -> AsyncGenerator[GlinerModel]:
    """Lifespan dependency: load the GLiNER2.5 checkpoint once at startup, unload it at shutdown."""
    model = GlinerModel(model_dir=settings.resolved_model_dir, device=settings.model_device or ModelDevice.CPU)
    yield model
    model.unload()
    logger.info("🛑 App shutdown. Cleaning up pygliner model.")


PyglinerModelDep = Annotated[GlinerModel, Depends(pygliner_model, scope="lifespan")]
