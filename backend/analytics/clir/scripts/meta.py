import torch
from clir import settings
from loguru import logger
from rich.pretty import pprint
from transformers import (
    AutoModel,
    AutoTokenizer,
    PreTrainedModel,
    PreTrainedTokenizerFast,
)

logger.debug(f"Loading model from {settings.model_dir}...")
initial_gpu_memory = torch.cuda.memory_allocated()
model: PreTrainedModel = AutoModel.from_pretrained(
    settings.model_dir, local_files_only=True
)
model.to("cuda")
after_gpu_memory = torch.cuda.memory_allocated()
memory_usage_mb = (after_gpu_memory - initial_gpu_memory) / (1024**2)
n_parameters = sum(param.numel() for param in model.parameters())
embed_dim = model.config.hidden_size

logger.debug(f"Loading the tokenizer from {settings.model_dir}...")
tokenizer: PreTrainedTokenizerFast = AutoTokenizer.from_pretrained(
    settings.model_dir, local_files_only=True, use_fast=True
)
max_tokens = tokenizer.model_max_length


pprint(
    {
        "n_parameters": n_parameters,
        "embed_dim": embed_dim,
        "max_tokens": max_tokens,
        "gpu_memory_usage_mb": memory_usage_mb,
    }
)
