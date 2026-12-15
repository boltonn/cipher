import asyncio
from collections.abc import AsyncGenerator
from functools import cache
from pathlib import Path
from typing import Annotated

import numpy as np
from fastapi import Depends
from langchain_text_splitters import RecursiveCharacterTextSplitter, TextSplitter
from loguru import logger
from tokenizers import Tokenizer
from transformers import PreTrainedTokenizerBase

from cipher.schemas._base.common import ModelDevice
from cipher.utils.fastapi.batch import Batcher
from clir.models.pytorch import TextEmbeddingPytorchModel
from clir.settings import Settings
from clir.utils.embedding import normalize, pool_np

settings = Settings()

# Most tokens (rows x longest row) in one forward pass; bounds GPU memory when long documents share a batch
MAX_BATCH_TOKENS = 32_768


class AsyncTextEmbeddingModel:
    """Text embeddings as a pipeline: chunk + tokenize in worker threads, then one model thread runs batches.

    The CPU stage uses the model's raw Rust tokenizer (same ids as the HF one, ~5x faster to chunk with),
    which threads can share because its truncation is set once and never changed, and which releases the
    GIL while encoding. Requests are batched across callers for the model, which is launch-bound on a GPU:
    a forward pass costs about the same for 1 sequence as for 32.
    """

    def __init__(self, model_dir: Path, device: ModelDevice | None = None):
        self._model = TextEmbeddingPytorchModel(model_dir=model_dir, device=device)
        self._raw_tokenizer = Tokenizer.from_file(str(Path(model_dir) / "tokenizer.json"))
        self._raw_tokenizer.enable_truncation(max_length=self._model.default_max_seq_length)
        self._batchers: dict[str, Batcher[list[list[int]], np.ndarray]] = {}

    def unload(self) -> None:
        """Release the underlying text embedding model."""
        self._model.unload()

    @property
    def tokenizer(self) -> PreTrainedTokenizerBase:
        """The model's tokenizer (copy it before chunking concurrently)."""
        return self._model.tokenizer

    def _token_count(self, text: str) -> int:
        return len(self._raw_tokenizer.encode(text, add_special_tokens=False).ids)

    @cache  # noqa: B019 -- one splitter per (size, overlap) for the model's lifetime
    def _splitter(self, chunk_size: int, chunk_overlap: int) -> TextSplitter:
        return RecursiveCharacterTextSplitter(
            chunk_size=chunk_size, chunk_overlap=chunk_overlap, length_function=self._token_count
        )

    def _tokenize(self, texts: list[str], *, is_query: bool) -> list[list[int]]:
        prefix = "Query: " if is_query else "Document: "
        return [encoding.ids for encoding in self._raw_tokenizer.encode_batch([f"{prefix}{text}" for text in texts])]

    def _prepare(
        self, text: str, *, chunk_size: int | None, chunk_overlap: int, max_chunks: int, is_query: bool
    ) -> list[list[int]]:
        splitter = self._splitter(chunk_size or self._model.tokenizer.model_max_length, chunk_overlap)
        return self._tokenize(splitter.split_text(text=text)[:max_chunks] or [text], is_query=is_query)

    def _embed_batch(self, requests: list[list[list[int]]], *, task: str) -> list[np.ndarray]:
        """Model thread: run every request's sequences in token-budgeted forward passes, longest first."""
        sequences = [ids for request in requests for ids in request]
        order = sorted(range(len(sequences)), key=lambda index: len(sequences[index]), reverse=True)
        vectors: list[np.ndarray] = [np.empty(0)] * len(sequences)
        start = 0
        while start < len(order):
            longest = len(sequences[order[start]])
            stop = min(len(order), start + max(1, MAX_BATCH_TOKENS // longest))
            group = order[start:stop]
            embeddings = self._model.infer(self._model.collate([sequences[index] for index in group]), task=task)
            for index, embedding in zip(group, embeddings, strict=True):
                vectors[index] = embedding
            start = stop
        results, offset = [], 0
        for request in requests:
            results.append(np.stack(vectors[offset : offset + len(request)]))
            offset += len(request)
        return results

    def _batcher(self, task: str) -> Batcher[list[list[int]], np.ndarray]:
        if task not in self._batchers:
            self._batchers[task] = Batcher(
                lambda requests: self._embed_batch(requests, task=task),
                max_batch_size=settings.max_batch_size,
                batch_wait_timeout_s=settings.batch_timeout,
            )
        return self._batchers[task]

    async def encode_passages(self, texts: list[str]) -> list[list[float]]:
        """Embed document passages exactly as `cipher embed-text` stores them (one vector per text)."""
        if not texts:
            return []
        sequences = await asyncio.to_thread(self._tokenize, texts, is_query=False)
        return (await self._batcher("retrieval")(sequences)).tolist()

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
        """Embed one text: chunked, each chunk embedded, then averaged.

        `is_query` states intent -- a search query (default) vs a document passage (e.g.
        "find similar" to a section) -- and the model applies its own prefix template.
        """
        sequences = await asyncio.to_thread(
            self._prepare,
            text,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            max_chunks=max_chunks,
            is_query=is_query,
        )
        embeddings = await self._batcher(task)(sequences)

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
