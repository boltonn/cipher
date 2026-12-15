from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Annotated

import numpy as np
import torch
from fastapi import Depends
from langchain_text_splitters import RecursiveCharacterTextSplitter
from loguru import logger

from cipher.schemas._base.common import ModelDevice
from cipher.utils.fastapi.batch import batch
from clir.models.pytorch import TextEmbeddingPytorchModel
from clir.settings import Settings
from clir.utils.chunk import get_chunker
from clir.utils.embedding import normalize, pool_np

settings = Settings()


class AsyncTextEmbeddingModel:
    def __init__(self, model_dir: Path, device: ModelDevice | None = None):
        self._model = TextEmbeddingPytorchModel(model_dir=model_dir, device=device)
        # self._collator = DataCollatorWithPadding(
        #     tokenizer=self._model.tokenizer,
        #     max_length=self._model.default_max_seq_length,
        # )

    def unload(self) -> None:
        """Release the underlying text embedding model."""
        self._model.unload()

    @property
    def tokenizer(self):
        """The model's tokenizer (copy it before chunking concurrently)."""
        return self._model.tokenizer

    async def encode_passages(self, texts: list[str]) -> list[list[float]]:
        """Embed document passages exactly as `cipher embed-text` stores them (one vector per text)."""
        return self._model.encode(texts, task="retrieval", is_query=False).tolist()

    async def infer(
        self,
        text: str,
        chunk_size: int | None = None,
        chunk_overlap: int = 0,
        max_chunks: int = 10,
        normalized: bool = True,
        average: bool = True,
        is_query: bool = True,
        task: str = "retrieval",
    ) -> list[float]:
        """Batch inference for text embedding model.

        `is_query` states intent -- a search query (default) vs a document passage (e.g.
        "find similar" to a section) -- and the model applies its own prefix template.
        """

        @batch(
            max_batch_size=settings.max_batch_size,
            batch_wait_timeout_s=settings.batch_timeout,
        )
        async def handle_batch(batch: dict[str, torch.Tensor]) -> np.ndarray:
            """WIP: Handle a batch of preprocessed model inputs and return embeddings."""
            # collated_batch = self._collator(batch)
            return self._model.infer(inputs=batch)

        chunker: RecursiveCharacterTextSplitter = get_chunker(
            tokenizer=self._model.tokenizer,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        chunks = chunker.split_text(text=text)[:max_chunks]
        logger.debug(f"Split text into {len(chunks)} chunks")
        model_inputs = self._model.preprocess(chunks, is_query=is_query)
        embeddings = self._model.infer(model_inputs, task=task)
        # embeddings = [await handle_batch(c) for c in model_inputs]

        if normalized:
            embeddings = np.array([normalize(e) for e in embeddings])

        if average:
            embeddings = pool_np(embeddings)

        return embeddings.tolist()


async def text_embedding_model() -> AsyncGenerator[AsyncTextEmbeddingModel]:
    """Lifespan dependency: load the text embedding model once at startup, unload it at shutdown."""
    model = AsyncTextEmbeddingModel(model_dir=settings.model_dir, device=settings.model_device)
    logger.info("✅ Text embedding model loaded.")
    yield model
    model.unload()
    logger.info("🛑 App shutdown. Cleaning up model.")


TextEmbeddingModelDep = Annotated[AsyncTextEmbeddingModel, Depends(text_embedding_model, scope="lifespan")]
