# Model batching: integration notes

**Built** 2026-12-15. Replaces the copy of Ray Serve's `@serve.batch` in `cipher-utils`.

## What it adds
No user-visible change. Single-item model calls in an analytic service are gathered into one batched
model call by a small typed batcher (`cipher.utils.fastapi.batch`). It has the same decorator and settings
as before, roughly twice the throughput under load, and the event loop stays free while the model runs.

## Requires in the target
Python 3.12. Nothing else.

## Data model
None.

## Files
- `libs/cipher-utils/src/cipher/utils/fastapi/batch.py`: rewritten. `Batcher(func, *, max_batch_size,
  batch_wait_timeout_s)` gathers items for `func(list) -> list`; `@batch(...)` makes a method into a
  per-instance `Batcher` (a `BatchedMethod` descriptor). A plain `def` batch function runs in a worker
  thread via `asyncio.to_thread`; an `async def` one runs on the loop. One batch at a time per instance; a
  failure goes to every caller in that batch; cancelled callers are dropped before the batch runs.
  Removed: Ray's arg flattening, Cython signature handling, async-generator batching, and the
  `_ray_serve_*` override attributes and `set_max_batch_size` setters (nothing used them).
- `libs/cipher-utils/tests/test_batch.py`: new.
- `analytics/setfitcv/src/setfitcv/api/deps.py`: the three `@batch` methods are plain `def` (were
  `async def` calling the model synchronously, which blocked the loop). `_handle_text_batch` right-pads
  token ids with `pad_sequence(..., padding_value=tokenizer.pad_token_id)` (was `torch.cat`, which crashed
  on texts of different token lengths whenever `IMAGE_EMBEDDING_MAX_BATCH_SIZE` > 1).
- `analytics/clir/src/clir/api/deps.py`: the unused `handle_batch` closure and its `batch` import removed.

## Config, services, dependencies
Unchanged: `IMAGE_EMBEDDING_MAX_BATCH_SIZE` / `IMAGE_EMBEDDING_BATCH_TIMEOUT` (setfitcv) and the clir
equivalents. Defaults stay batch size 1, so batching is off until raised.

## Order
Copy `batch.py`, then the setfitcv `deps.py` changes. Only the decorator form `@batch(max_batch_size=...,
batch_wait_timeout_s=...)` with keyword arguments is supported; a bare `@batch` must become `@batch()`.

## Check it works
- `uv run --no-sync pytest libs/cipher-utils/tests/test_batch.py` → 8 passed.
- CLIP on the dev box, batch 32 vs 1: embeddings match to 4e-7; text embedding 83 → 260/s (CPU).
- Simulated GPU model, 2000 concurrent calls, batch 32: 3683 req/s vs 2266 with the Ray copy; p50 latency
  268 vs 432 ms; a lone call's latency unchanged (model time + `batch_wait_timeout_s`).
- `POST /api/images/search/text` → 200 with results.

## Gotchas
- A batch function must return one result per item, in order; otherwise every caller gets a `ValueError`.
- Batched setfitcv calls on CPU gain little for images: an image embed is ~80 ms of compute, so batching
  pays off on GPU (`IMAGE_EMBEDDING_MODEL_DEVICE=cuda`) or for text.
