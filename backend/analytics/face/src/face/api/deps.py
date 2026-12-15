from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends
from fastapi.concurrency import run_in_threadpool
from loguru import logger
from PIL import Image

from cipher.schemas._base.common import ModelDevice
from cipher.schemas.identity.face import FaceAnnotation
from face.model import InsightFaceModel
from face.settings import Settings

settings = Settings()


class AsyncInsightFaceModel(InsightFaceModel):
    async def infer_async(self, img: Image.Image, min_conf: float = 0.3, min_size: int = 30) -> list[FaceAnnotation]:
        """Run face detection/embedding off the event loop (CPU/GPU bound)."""
        return await run_in_threadpool(self.infer, img, min_conf, min_size)


async def face_model() -> AsyncGenerator[AsyncInsightFaceModel]:
    """Lifespan dependency: load the InsightFace model once at startup, unload it at shutdown."""
    model = AsyncInsightFaceModel(
        model_dir=settings.model_dir,
        device=settings.model_device or ModelDevice.CPU,
    )
    logger.info("✅ InsightFace model loaded.")
    yield model
    model.unload()
    logger.info("🛑 App shutdown. Cleaning up InsightFace model.")


FaceModelDep = Annotated[AsyncInsightFaceModel, Depends(face_model, scope="lifespan")]
