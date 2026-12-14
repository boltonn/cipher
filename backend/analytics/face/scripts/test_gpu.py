"""Diagnostic script to confirm InsightFace is actually running on the GPU.

Reports onnxruntime's available providers, then loads the InsightFace model
and prints which execution provider each sub-model (detection, recognition,
etc.) ended up on -- insightface silently falls back to CPU per sub-model if
CUDA init fails, so `device=cuda` succeeding is not proof GPU is in use.
"""

from pathlib import Path
from time import perf_counter
from typing import Annotated

import numpy as np
import typer
from face.model import InsightFaceModel
from loguru import logger
from PIL import Image

from cipher.schemas._base.common import ModelDevice

app = typer.Typer()


def _synthetic_image(size: int = 640) -> Image.Image:
    """Blank fallback image when no real photo is provided (won't detect a face)."""
    return Image.fromarray(np.full((size, size, 3), 200, dtype=np.uint8))


@app.command()
def main(
    model_dir: Annotated[Path, typer.Option(help="Path to the InsightFace model directory")],
    image: Annotated[
        Path | None,
        typer.Option(help="Path to a photo with a face; omit to just smoke-test provider loading"),
    ] = None,
    device: Annotated[ModelDevice, typer.Option(help="Device to run on")] = ModelDevice.CUDA,
):
    """Load the model and report which device each sub-model runs on."""
    import onnxruntime

    logger.info(f"onnxruntime {onnxruntime.__version__}, available providers: {onnxruntime.get_available_providers()}")

    start = perf_counter()
    model = InsightFaceModel(model_dir=model_dir, device=device)
    logger.info(f"Model loaded in {perf_counter() - start:.2f}s")

    for taskname, submodel in model.model.models.items():
        session = getattr(submodel, "session", None)
        providers = session.get_providers() if session else "unknown"
        logger.info(f"  {taskname}: {providers}")
        if device == ModelDevice.CUDA and session and "CUDAExecutionProvider" not in providers:
            logger.warning(f"  {taskname} fell back to CPU despite device=cuda")

    img = Image.open(image).convert("RGB") if image else _synthetic_image()
    if image is None:
        logger.warning("No --image given; using a blank image, so 0 faces detected is expected")

    start = perf_counter()
    faces = model.infer(img)
    elapsed = perf_counter() - start
    logger.success(f"Detected {len(faces)} face(s) in {elapsed * 1000:.0f}ms")
    for i, face in enumerate(faces):
        logger.info(f"  face {i}: confidence={face['confidence']:.3f} bbox={face['bbox']}")


if __name__ == "__main__":
    app()
