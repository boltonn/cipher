from collections.abc import AsyncGenerator
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

import numpy as np
from fastapi import Depends
from langchain_text_splitters import RecursiveCharacterTextSplitter, TextSplitter
from loguru import logger
from transformers import PreTrainedTokenizerBase

from cipher.schemas._base.common import ModelDevice
from cipher.utils.fastapi.batch import Batcher, Workers
from clir.models.pytorch import TextEmbeddingPytorchModel
from clir.settings import Settings
from clir.utils.embedding import normalize, pool_np

settings = Settings()

# Most tokens (rows x longest row) in one forward pass; bounds GPU memory when long documents share a batch
MAX_BATCH_TOKENS = 32_768
# Tokenizer copies (one per concurrent preprocessing call); each costs ~0.5 s to make at startup
PREPROCESS_WORKERS = 4


@dataclass
class _Preprocessor:
    """One worker's chunker + tokenizer (its own copy: a shared fast tokenizer raises "Already borrowed")."""

    tokenizer: PreTrainedTokenizerBase
    max_length: int
    chunkers: dict[tuple[int, int], TextSplitter] = field(default_factory=dict)

    def chunk(self, text: str, *, chunk_size: int | None, chunk_overlap: int) -> list[str]:
        key = (chunk_size or self.tokenizer.model_max_length, chunk_overlap)
        if key not in self.chunkers:
            self.chunkers[key] = RecursiveCharacterTextSplitter.from_huggingface_tokenizer(
                tokenizer=self.tokenizer, chunk_size=key[0], chunk_overlap=chunk_overlap
            )
        return self.chunkers[key].split_text(text=text)

    def tokenize(self, texts: list[str], *, is_query: bool) -> list[list[int]]:
        prefix = "Query: " if is_query else "Document: "
        return self.tokenizer([f"{prefix}{text}" for text in texts], truncation=True, max_length=self.max_length)[
            "input_ids"
        ]

    def prepare(
        self, text: str, *, chunk_size: int | None, chunk_overlap: int, max_chunks: int, is_query: bool
    ) -> list[list[int]]:
        chunks = self.chunk(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)[:max_chunks] or [text]
        return self.tokenize(chunks, is_query=is_query)


class AsyncTextEmbeddingModel:
    """Text embeddings as a pipeline: chunk + tokenize in worker threads, then one model thread runs batches.

    The CPU stage runs per request in parallel (fast tokenizers release the GIL). Requests are batched
    across callers for the model, which is launch-bound on a GPU: a forward pass costs about the same
    for 1 sequence as for 32.
    """

    def __init__(self, model_dir: Path, device: ModelDevice | None = None):
        self._model = TextEmbeddingPytorchModel(model_dir=model_dir, device=device)
        self._workers = Workers(
            [
                _Preprocessor(tokenizer=deepcopy(self._model.tokenizer), max_length=self._model.default_max_seq_length)
                for _ in range(PREPROCESS_WORKERS)
            ]
        )
        self._batchers: dict[str, Batcher[list[list[int]], np.ndarray]] = {}

    def unload(self) -> None:
        """Release the underlying text embedding model."""
        self._model.unload()

    @property
    def tokenizer(self) -> PreTrainedTokenizerBase:
        """The model's tokenizer (copy it before chunking concurrently)."""
        return self._model.tokenizer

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
        sequences = await self._workers.run(_Preprocessor.tokenize, texts, is_query=False)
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
        sequences = await self._workers.run(
            _Preprocessor.prepare,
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
