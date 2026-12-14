"""Throughput benchmark for InsightFace inference.

Reports steady-state per-image and per-face latency after a warm-up pass
(the first inference call pays a one-off cuDNN algorithm-search cost that
isn't representative of real throughput). Point it at a directory of real
photos for a representative mix of face counts, or omit --images-dir to
repeat a single image for a quick sanity check.
"""

import statistics
from pathlib import Path
from time import perf_counter
from typing import Annotated

import typer
from face.model import InsightFaceModel
from loguru import logger
from PIL import Image

from cipher.schemas._base.common import ModelDevice

app = typer.Typer()

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


@app.command()
def main(
    model_dir: Annotated[Path, typer.Option(help="Path to the InsightFace model directory")],
    images_dir: Annotated[
        Path | None,
        typer.Option(help="Directory of photos to benchmark over; omit to repeat a single --image"),
    ] = None,
    image: Annotated[
        Path,
        typer.Option(help="Single image to repeat when --images-dir isn't given"),
    ] = Path(__file__).parent.parent / "tests" / "assets" / "t1.jpg",
    device: Annotated[ModelDevice, typer.Option(help="Device to run on")] = ModelDevice.CUDA,
    warmup: Annotated[int, typer.Option(help="Warm-up calls before timing starts")] = 3,
    iterations: Annotated[int, typer.Option(help="Repeat count when using a single --image")] = 20,
):
    """Time steady-state face inference over the images."""
    model = InsightFaceModel(model_dir=model_dir, device=device)

    if images_dir:
        paths = sorted(p for p in images_dir.rglob("*") if p.suffix.lower() in IMAGE_EXTENSIONS)
        if not paths:
            raise typer.BadParameter(f"No images found under {images_dir}")
    else:
        paths = [image] * iterations

    images = [Image.open(p).convert("RGB") for p in paths]

    logger.info(f"Warming up ({warmup} calls)...")
    for img in images[:warmup]:
        model.infer(img)

    logger.info(f"Benchmarking {len(images)} image(s)...")
    image_times, face_counts = [], []
    for img in images:
        start = perf_counter()
        faces = model.infer(img)
        image_times.append(perf_counter() - start)
        face_counts.append(len(faces))

    total_time = sum(image_times)
    total_faces = sum(face_counts)
    per_image_ms = [t * 1000 for t in image_times]

    logger.success(
        f"{len(images)} images, {total_faces} faces, {total_time:.2f}s total "
        f"({total_time / len(images) * 1000:.0f}ms/image avg)"
    )
    logger.info(
        f"  per-image ms: mean={statistics.mean(per_image_ms):.0f} median={statistics.median(per_image_ms):.0f} "
        f"min={min(per_image_ms):.0f} max={max(per_image_ms):.0f}"
    )
    if total_faces:
        logger.info(f"  per-face ms (approx): {total_time / total_faces * 1000:.0f}")
    logger.info(f"  projected for 700 images at this rate: {total_time / len(images) * 700:.0f}s")


if __name__ == "__main__":
    app()
