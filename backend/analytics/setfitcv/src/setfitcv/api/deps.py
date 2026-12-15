import asyncio
from collections.abc import AsyncGenerator
from io import BytesIO
from pathlib import Path
from typing import Annotated

import numpy as np
import torch
from fastapi import Depends
from loguru import logger
from PIL import Image, ImageOps

from cipher.schemas._base.common import ModelDevice
from cipher.utils.fastapi.batch import batch
from setfitcv.heads import TagHeads
from setfitcv.model import CLIP
from setfitcv.settings import Settings

settings = Settings()


class AsyncImageEmbeddingModel:
    def __init__(self, model_dir: Path | str, device: ModelDevice | None = None, heads_dir: Path | None = None):
        self._model = CLIP(model_dir=Path(model_dir), device=device)
        self.heads = TagHeads.load(heads_dir) if heads_dir else None
        if self.heads is not None:
            logger.info(f"Loaded {len(self.heads.tags)} tag heads ({self.heads.version})")

    def unload(self) -> None:
        """Release the underlying CLIP model."""
        self._model.decommission()

    @batch(
        max_batch_size=settings.max_batch_size,
        batch_wait_timeout_s=settings.batch_timeout,
    )
    def _handle_image_batch(self, tensor_list: list[torch.Tensor]) -> list[list[float]]:
        # Concatenate individual [1, 3, 224, 224] tensors into one [N, 3, 224, 224]
        return self._model.embed_imgs_batch(torch.cat(tensor_list, dim=0))

    @batch(
        max_batch_size=settings.max_batch_size,
        batch_wait_timeout_s=settings.batch_timeout,
    )
    def _handle_text_batch(self, tensor_list: list[torch.Tensor]) -> list[list[float]]:
        # Right-pad [1, L] token ids of differing lengths; CLIP's causal mask and EOS pooling ignore the padding
        batched_tensors = torch.nn.utils.rnn.pad_sequence(
            [tensor[0] for tensor in tensor_list], batch_first=True, padding_value=self._model.tokenizer.pad_token_id
        )
        return self._model.embed_txt_batch(batched_tensors)

    @batch(
        max_batch_size=settings.max_batch_size,
        batch_wait_timeout_s=settings.batch_timeout,
    )
    def _handle_image_score_batch(self, tensor_list: list[torch.Tensor]) -> list[tuple[list[float], dict[str, float]]]:
        if self.heads is None:
            raise ValueError("No tag heads loaded (set IMAGE_HEADS_DIR)")
        embeddings, scores = self._model.embed_and_score_imgs_batch(torch.cat(tensor_list, dim=0), self.heads)
        return list(zip(embeddings, scores, strict=True))

    async def infer_image_with_tags(self, image_bytes: bytes) -> tuple[list[float], dict[str, float]]:
        """The image embedding plus every tag head's score, from one batched GPU pass."""
        if self.heads is None:
            raise ValueError("No tag heads loaded (set IMAGE_HEADS_DIR)")
        return await self._handle_image_score_batch(await asyncio.to_thread(self._pixels, image_bytes))

    def classify_embeddings(self, embeddings: list[list[float]]) -> list[dict[str, float]]:
        """Score stored embeddings with the tag heads (CPU; no image needed)."""
        if self.heads is None:
            raise ValueError("No tag heads loaded (set IMAGE_HEADS_DIR)")
        return self.heads.as_dicts(self.heads.score(np.asarray(embeddings, dtype=np.float32)))

    def _pixels(self, image_bytes: bytes) -> torch.Tensor:
        """Worker thread: decode, apply EXIF orientation, and preprocess to a [1, 3, 224, 224] tensor."""
        image = ImageOps.exif_transpose(Image.open(BytesIO(image_bytes)).convert("RGB"))
        return self._model.preprocess_imgs([image])

    async def infer_image(self, image_bytes: bytes) -> list[float]:
        """Embed one image: preprocessed in a worker thread, then batched with other callers for the model."""
        return await self._handle_image_batch(await asyncio.to_thread(self._pixels, image_bytes))

    async def infer_text(self, text: str) -> list[float]:
        """Embed one text, batched with other callers for the model.

        Tokenized on the event loop: CLIP text stops at 77 tokens (~0.1 ms), less than a hop to a worker thread,
        and only the loop uses this tokenizer, so it is never shared across threads.
        """
        return await self._handle_text_batch(self._model.preprocess_txt([text])["input_ids"])


async def image_embedding_model() -> AsyncGenerator[AsyncImageEmbeddingModel]:
    """Lifespan dependency: load the image embedding model once at startup, unload it at shutdown."""
    model = AsyncImageEmbeddingModel(
        model_dir=settings.model_dir,
        device=settings.device,
        heads_dir=settings.heads_dir if settings.classify else None,
    )
    logger.info("✅ Image embedding model loaded.")
    yield model
    model.unload()
    logger.info("🛑 App shutdown. Cleaning up model.")


ImageEmbeddingModelDep = Annotated[AsyncImageEmbeddingModel, Depends(image_embedding_model, scope="lifespan")]
