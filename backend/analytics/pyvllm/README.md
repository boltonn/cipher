# pyvllm

Every local model on one vLLM install. Each model is its own `vllm serve` process with an
OpenAI-compatible API; this analytic installs vLLM once and starts and stops the models.

| Model | Handle | Port | GPU | Used by |
|---|---|---|---|---|
| Gemma 4 E4B (`google/gemma-4-E4B-it`, Apache-2.0; the production model) | `llm` | 8008 | 1 | chat, pyprompt, `extract-llm`, identity-document reading |
| Gemma 4 E4B (`google/gemma-4-E4B-it`, Apache-2.0) | `translate` | 8012 | 0 | pyprompt's `translate` pack: search-result, file and `cipher translate` translation (started by the job, or `pyvllm up translate` for interactive use) |

Specs live in `src/pyvllm/models.py`. For another machine, set `MODEL_DIR` (or `PYVLLM_MODEL_DIR`, the Gemma folder itself),
`PYVLLM_LLM_GPU`, `PYVLLM_TRANSLATE_GPU` (GPU indexes) and `PYVLLM_GPU_MEMORY` (share of the GPU, default 0.9).

## Run

```bash
uv run pyvllm install                              # .venv-vllm with vLLM 0.30 (cu129; --cuda for another)
cipher download-models --only gemma-4-E4B-it       # the weights, into MODEL_DIR
uv run pyvllm up llm
uv run pyvllm status
uv run pyvllm down llm
```

Set `VLLM_API_KEY` to require a key (vLLM reads it). The models listen on every network interface; `PYVLLM_HOST=127.0.0.1`
keeps them to this computer.
