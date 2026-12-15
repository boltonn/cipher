"""HuggingFace model wrapper with separated preprocessing and inference."""

import json
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from transformers import (
    AutoModel,
    AutoTokenizer,
    PreTrainedModel,
    PreTrainedTokenizerBase,
    Qwen3Config,
    Qwen3Model,
)
from transformers.utils import is_flash_attn_2_available

from cipher.schemas._base.common import ModelDevice
from clir.models.base import Model
from clir.models.registry import ModelConfig, get_model_config_from_name
from clir.schemas import ConversationChunkTokenized


def _resolve_attn_implementation() -> str:
    """Determines the best attention implementation available.

    1. flash_attention_2: If package is installed and hardware (Ampere+) supports it.
    2. sdpa: Built-in PyTorch 2.x "Accelerated Transformers" (no install needed).
    3. eager: Standard PyTorch (slowest, highest memory).
    """
    if is_flash_attn_2_available():
        return "flash_attention_2"

    # Check if PyTorch version is 2.0 or higher for SDPA
    if hasattr(torch.nn.functional, "scaled_dot_product_attention"):
        return "sdpa"

    return "eager"


def _resolve_dtype(device: str) -> torch.dtype:
    """Use bfloat16 for modern GPUs, float32 otherwise."""
    if device == "cuda" and torch.cuda.is_available():
        major, _ = torch.cuda.get_device_capability()
        if major >= 8:
            return torch.bfloat16
    return torch.float32


MERGED_TASK = "retrieval"


def _load_merged(model_dir: Path, *, task: str, device: str, dtype: torch.dtype, attn_impl: str) -> PreTrainedModel:
    """Jina v5's base Qwen3 weights with one task's LoRA adapter merged in.

    The adapter is merged in float32 and the result cast to `dtype`: a merged model runs ~1.4-1.7x faster
    than switching adapters (a third of the matmuls), and float32 merging keeps its vectors as close to the
    adapter model's as the adapter model is to itself across runs.
    """
    from peft import PeftModel

    config = Qwen3Config.from_dict(json.loads((model_dir / "config.json").read_text()))
    base = Qwen3Model.from_pretrained(model_dir, config=config, dtype=torch.float32, attn_implementation=attn_impl)
    merged = PeftModel.from_pretrained(base, model_dir / "adapters" / task).merge_and_unload()
    return merged.to(device=device, dtype=dtype)


class TextEmbeddingPytorchModel(Model):
    def __init__(
        self,
        model_dir: Path,
        device: ModelDevice | None = None,
        default_max_seq_length: int | None = None,
        config: ModelConfig | None = None,
    ):
        self.load(
            model_dir=model_dir,
            device=device,
            default_max_seq_length=default_max_seq_length,
            config=config,
        )

    def load(
        self,
        model_dir: Path,
        device: ModelDevice | None = None,
        default_max_seq_length: int | None = None,
        config: ModelConfig | None = None,
    ) -> None:
        """Load the model and tokenizer."""
        model_dir = Path(model_dir)
        assert model_dir.exists(), f"Model directory {model_dir} does not exist."

        self.device = device or (ModelDevice.CUDA if torch.cuda.is_available() else ModelDevice.CPU)

        if config is None:
            config = get_model_config_from_name(model_dir)
        self.config = config

        dtype = _resolve_dtype(self.device)
        attn_impl = _resolve_attn_implementation()

        self.merged_task: str | None = None
        if config.use_task_id and (model_dir / "adapters" / MERGED_TASK).is_dir():
            self.model: PreTrainedModel = _load_merged(
                model_dir, task=MERGED_TASK, device=self.device, dtype=dtype, attn_impl=attn_impl
            )
            self.merged_task = MERGED_TASK
        else:
            self.model = AutoModel.from_pretrained(
                model_dir,
                local_files_only=True,
                trust_remote_code=True,
                dtype=dtype,
                attn_implementation=attn_impl,
            ).to(self.device)
        self.model.eval()
        self._active_task: str | None = None

        self.tokenizer: PreTrainedTokenizerBase = AutoTokenizer.from_pretrained(
            model_dir, use_fast=True, local_files_only=True, trust_remote_code=True
        )

        self.default_max_seq_length = default_max_seq_length or self.tokenizer.model_max_length

    def unload(self) -> None:
        """Unload the model from memory."""
        del self.model
        del self.tokenizer
        torch.cuda.empty_cache()

    def preprocess(
        self,
        batch: list[str],
        is_query: bool = True,
        max_length: int | None = None,
        **tokenizer_kwargs,
    ) -> dict:
        """Tokenize a batch of texts with the appropriate prompt template and return model inputs."""
        # Jina v5 strictly expects 'Query: ' or 'Document: ' (Title Case)
        prefix = "Query: " if is_query else "Document: "
        text_batch = [f"{prefix}{t}" for t in batch]

        max_length = max_length or self.default_max_seq_length

        return self.tokenizer(
            text_batch,
            return_tensors="pt",
            padding=True,
            truncation=True,
            max_length=max_length,
            **tokenizer_kwargs,
        )

    def preprocess_post_tokenization(
        self,
        chunks: list[ConversationChunkTokenized],
    ) -> dict[str, torch.Tensor]:
        """Takes the output of MessageChunker and prepares a batch for the GPU."""
        # 1. Collate the individual chunk tensors into a padded batch
        max_len = max(c.input_ids.shape[0] for c in chunks)
        batch_size = len(chunks)

        # Use the model's actual pad token
        pad_id = self.tokenizer.pad_token_id if self.tokenizer.pad_token_id is not None else 0

        input_ids = torch.full((batch_size, max_len), pad_id, dtype=torch.long)
        attention_mask = torch.zeros(batch_size, max_len, dtype=torch.long)

        for i, chunk in enumerate(chunks):
            length = chunk.input_ids.shape[0]
            input_ids[i, :length] = chunk.input_ids
            attention_mask[i, :length] = chunk.attention_mask

        return {
            "input_ids": input_ids,
            "attention_mask": attention_mask,
        }

    def collate(self, sequences: list[list[int]]) -> dict[str, torch.Tensor]:
        """Right-pad token id lists into one batch (pinned on CUDA so the copy to the GPU doesn't block)."""
        pad_id = self.tokenizer.pad_token_id if self.tokenizer.pad_token_id is not None else 0
        input_ids = torch.full((len(sequences), max(map(len, sequences))), pad_id, dtype=torch.long)
        attention_mask = torch.zeros_like(input_ids)
        for row, ids in enumerate(sequences):
            input_ids[row, : len(ids)] = torch.tensor(ids, dtype=torch.long)
            attention_mask[row, : len(ids)] = 1
        if self.device == ModelDevice.CUDA:
            return {"input_ids": input_ids.pin_memory(), "attention_mask": attention_mask.pin_memory()}
        return {"input_ids": input_ids, "attention_mask": attention_mask}

    def infer(
        self,
        inputs: dict[str, torch.Tensor],
        task: str = "retrieval",
        truncate_dim: int | None = None,
    ) -> np.ndarray:
        """Run the model forward pass and return embeddings. Expects preprocessed inputs."""
        device_inputs = {k: v.to(self.device, non_blocking=True) for k, v in inputs.items()}

        # Jina v5 tasks are LoRA adapters: one merged in at load, else switched (~20 ms) on a change of task
        if self.merged_task is not None:
            if task != self.merged_task:
                raise ValueError(f"Task '{task}' is not available: only '{self.merged_task}' is merged into the model.")
        elif task != self._active_task and hasattr(self.model, "set_adapter"):
            self.model.set_adapter([task])
            self._active_task = task

        with torch.inference_mode():
            outputs = self.model(**device_inputs)
            hidden = outputs.last_hidden_state
            mask = device_inputs.get("attention_mask")

            # LAST-TOKEN POOLING (The Jina v5 Standard)
            if mask is None:
                pooled = hidden[:, -1]
            else:
                # Find the last 1 in the attention mask
                sequence_lengths = mask.sum(dim=1) - 1
                pooled = hidden[
                    torch.arange(hidden.shape[0], device=hidden.device),
                    sequence_lengths,
                ]

            if truncate_dim is not None:
                pooled = pooled[:, :truncate_dim]

            # Normalize in float32 even when inference runs in bfloat16 (modern GPUs, see
            # _resolve_dtype) -- bf16's ~3-decimal-digit precision leaves the result's
            # magnitude off by up to ~0.2%, which downstream consumers relying on a strict
            # unit-length vector (e.g. Elasticsearch's dot_product similarity, tolerance
            # ~1e-4) reject outright. Normalizing in float32 brings it to exactly 1.0.
            embeddings = F.normalize(pooled.float(), p=2, dim=-1)

        return embeddings.detach().cpu().float().numpy()

    def encode(
        self,
        batch: list[str],
        task: str = "retrieval",
        is_query: bool = True,
        max_length: int | None = None,
    ) -> np.ndarray:
        """Convenience wrapper combining both stages."""
        inputs = self.preprocess(batch, is_query=is_query, max_length=max_length)
        return self.infer(inputs, task=task)
