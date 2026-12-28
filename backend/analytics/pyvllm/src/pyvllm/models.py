"""The models pyvllm serves: one `vllm serve` process each, all from the same install."""

import json
from dataclasses import dataclass, field

from pyvllm.settings import settings


@dataclass(frozen=True)
class ModelSpec:
    """How to serve one model.

    Attributes:
        name: Short handle used by the CLI and jobs (`llm`, `translate`).
        model: Hugging Face repo id or local directory passed to `vllm serve`.
        served_name: Model name clients send in requests.
        port: Port of its OpenAI-compatible API.
        gpu: GPU index it runs on (`CUDA_VISIBLE_DEVICES`).
        gpu_memory_utilization: Share of that GPU vLLM may claim.
        args: Further `vllm serve` flags.
    """

    name: str
    model: str
    served_name: str
    port: int
    gpu: int
    gpu_memory_utilization: float
    args: list[str] = field(default_factory=list)

    @property
    def base_url(self) -> str:
        """Root URL of the model's OpenAI-compatible API."""
        return f"http://localhost:{self.port}"


def model_at(base_url: str | None) -> str | None:
    """The handle of the local model serving `base_url` (`http://localhost:8008/v1`), None when it isn't one of ours."""
    root = (base_url or "").rstrip("/").removesuffix("/v1").replace("127.0.0.1", "localhost")
    return next((name for name, spec in MODELS.items() if spec.base_url == root), None)


MODELS: dict[str, ModelSpec] = {
    # Always-on assistant for chat, pyprompt and extract-llm: Gemma 4 E4B, the production model (the same
    # weights as `translate`, on the other GPU). bf16 weights are 15 GB; its KV cache is small (2 KV heads,
    # 512-token sliding window), so one request may use 24k (agent runs of 6+ tool calls overflowed 16k).
    # Gemma multimodal on Ampere needs TRITON_ATTN; one image per request for document reading.
    "llm": ModelSpec(
        name="llm",
        model=str(settings.model_dir.expanduser()) if settings.model_dir else "",
        served_name="google/gemma-4-E4B-it",
        port=8008,
        gpu=settings.llm_gpu,
        gpu_memory_utilization=settings.gpu_memory,
        args=[
            "--dtype",
            "bfloat16",
            "--max-model-len",
            "24576",
            "--max-num-seqs",
            "16",
            "--attention-backend",
            "TRITON_ATTN",
            "--generation-config",
            "vllm",
            "--enable-auto-tool-choice",
            "--tool-call-parser",
            "gemma4",
            "--reasoning-parser",
            "gemma4",
            "--default-chat-template-kwargs",
            json.dumps({"enable_thinking": False}),
            "--limit-mm-per-prompt",
            json.dumps({"image": 1, "audio": 0, "video": 0}),
        ],
    ),
    # Translation (text, formatted text and images) for pyprompt's `translate` pack. bf16 weights
    # are 15 GB, so it takes most of its GPU; Gemma multimodal on Ampere needs TRITON_ATTN.
    "translate": ModelSpec(
        name="translate",
        model=str(settings.model_dir.expanduser()) if settings.model_dir else "",
        served_name="google/gemma-4-E4B-it",
        port=8012,
        gpu=settings.translate_gpu,
        gpu_memory_utilization=settings.gpu_memory,
        args=[
            "--dtype",
            "bfloat16",
            "--max-model-len",
            "8192",
            "--max-num-seqs",
            "64",
            "--attention-backend",
            "TRITON_ATTN",
            "--generation-config",
            "vllm",
            "--limit-mm-per-prompt",
            json.dumps({"image": 1, "audio": 0, "video": 0}),
        ],
    ),
}
