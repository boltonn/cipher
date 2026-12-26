# Model batching: integration notes

**Built** 2026-12-15. Replaces the copy of Ray Serve's `@serve.batch` in `cipher-utils` and turns the text
(clir) and image (setfitcv) model wrappers into CPU → model pipelines.

## What it adds
No user-visible change. Each model wrapper now has two stages:
1. **CPU stage, per request, in worker threads.** Decode and preprocess images; chunk and tokenize text.
2. **Model stage.** One worker thread per batcher. It gathers requests from concurrent callers into one
   forward pass, then hands each caller its own result.

The event loop stays free throughout, and while the model runs one batch, the CPU stage prepares the next.

Measured on an RTX 3090 (256 concurrent queries, 64 documents of 300–900 words, 64 photos of 1600×1200):

| | before | after |
|---|---|---|
| clir queries | 11.6/s | 215–247/s |
| clir documents (`chunk_size=256`) | 7.0/s | 15.1–15.6/s |
| CLIP images | 22.8/s | 70–102/s |
| CLIP texts | 1563/s | 980–1490/s (noise; each run lasts 0.2 s) |

On CPU (how the API runs them), a lone clir query drops from 166 to 122 ms, concurrent queries go from
6.9 to 24.8/s, and CLIP images from 9.7 to 11.3/s. Vectors are unchanged: CLIP is bit-identical, and clir
has a minimum cosine of 0.99985 against before (bf16 noise from different batch shapes).

### clir: retrieval adapter merged into the weights
Every caller embeds with the `retrieval` task, so `TextEmbeddingPytorchModel` now loads Jina v5's base Qwen3
weights in float32, merges that one LoRA adapter in, and casts to the runtime dtype. Each forward pass does a
third of the matmuls it did. Measured against 400 stored chunk embeddings: recomputing them with the adapter
model gives a minimum cosine of 0.9931 (median 0.99994); the merged model 0.9936 (median 0.99992). Top-10
neighbours shared: 99.4%. No re-embed needed.

| | adapter | merged |
|---|---|---|
| GPU forward, 1 query | 46.5 ms | 26.9 ms |
| GPU forward, 32 queries | 51.3 ms | 36.0 ms |
| GPU forward, 32 chunks of ~520 tokens | 602 ms | 370 ms |
| CPU, one query (the API) | 161 ms | 123 ms |
| Load | 2.6 s | 1.3 s (CPU) / 2.0 s (GPU) |

### Batch steps, end to end (3090, with the database)
| | before | after |
|---|---|---|
| `cipher embed-text`, 300 text files → 1,337 chunks | 59 chunks/s | 102 chunks/s |
| `cipher detect-faces`, 200 WIDER FACE group photos | 5.7–6.3 images/s | 16.0–16.6 images/s |
| `cipher detect-faces`, same, CPU | 1.4 images/s | 2.3 images/s |

`embed-text` gains from the adapter caching (59 → 65), the merge (→ 85) and a separate embedder stage
(→ 102): the model now encodes the next batch while the consumer writes the last, and is busy 12 of the
13 s. Same chunks and the same face count before and after.

### Other models
Measured the same way: 3090 for GPU, the dev box for CPU. Outputs were compared against before each change.

| | before | after | how |
|---|---|---|---|
| nerd `/infer`, 200 at once, GPU | 22.4 texts/s | 152.7 texts/s | `Batcher` over the existing packed `infer_batch`; same spans on 200/200 texts |
| nerd `/infer`, 200 at once, CPU | 1.8 texts/s | 2.7 texts/s | same |
| face, group photos, GPU, one at a time | 11.1 images/s | 23.5 images/s | BGR image made contiguous once; same faces, cosine 1.0 |
| face, GPU, 4 at once (`detect-faces`) | 23.5 images/s | 40 images/s | `INFER_CONCURRENCY = 4` images in the model at once |
| face, CPU | 1.9 images/s | 2.5 images/s | contiguous BGR; all of a photo's faces in one recognition call (CPU only) |
| `cipher detect-faces`, 200 group photos, GPU, end to end | 5.7–6.3 images/s | 16.0–16.6 images/s | the above, with the database; same 2,854 faces |
| `cipher detect-faces`, same, CPU | 1.4 images/s | 2.3 images/s | same |

Tried and rejected:
- **Batched face recognition on a GPU** (all faces of a photo in one ArcFace call). It is faster with a fixed
  batch size, but slower on real photos (11.9 vs 26.1 images/s), even with batch sizes padded to powers of
  two: a changing input shape costs onnxruntime's CUDA provider more than the calls it saves. On CPU it
  gains, so `InsightFaceModel` batches only there (`_batch_recognition`); outputs identical (cosine 1.0).
- **GLiNER2.5 (`pygliner`).** It is compute-bound on the GPU: a chunk takes 195 ms alone and 177 ms in a
  batch of 8. fp16 autocast is slower (366 vs 313 ms per text) and changes a few spans. Two threads gain
  7%; four threads halve throughput. Left as is.
- **filetyper** (tiny CPU model), **pyvllm / pyocr's jina engine / pyprompt** (vLLM batches internally):
  not worth wrapping.

## Requires in the target
Python 3.12. `tokenizers` (already present through transformers) is now a declared clir dependency.

## Data model
None.

## Files
- `libs/cipher-utils/src/cipher/utils/fastapi/batch.py`: rewritten.
  - `Batcher(func, *, max_batch_size, batch_wait_timeout_s)` gathers items for `func(list) -> list`.
  - `@batch(...)` turns a method into a per-instance `Batcher`, via the `BatchedMethod` descriptor.
  - A plain `def` batch function runs in a worker thread; an `async def` one runs on the loop.
  - One batch runs at a time per batcher. A failure goes to every caller in that batch, and cancelled
    callers are dropped before their batch runs.
  - Removed from the Ray copy: argument flattening, Cython signatures, async-generator batching, the
    `_ray_serve_*` attributes and the setters. Nothing used them.
- `libs/cipher-utils/tests/test_batch.py`: new.
- `analytics/clir/src/clir/models/pytorch.py`:
  - `set_adapter` (LoRA task switch, ~20 ms) now runs only when the task changes, and `eval()` runs once at
    load. Together these were ~30 ms of every call.
  - `collate(sequences)` right-pads token id lists, into pinned memory on CUDA.
  - `infer` copies to the device with `non_blocking=True`.
  - The batch `cipher embed-text` path benefits from the adapter and `eval()` fixes too.
  - `_load_merged` (Jina v5 with an `adapters/retrieval` folder): base `Qwen3Model` from a `Qwen3Config`
    read off `config.json`, `PeftModel.from_pretrained(...).merge_and_unload()` in float32, then cast.
    `merged_task` is `"retrieval"`; `infer` with any other task raises `ValueError`. Models without
    adapters (multilingual-e5) load as before. The unused `_get_task_id` is gone.
- `analytics/clir/tests/test_jinja.py`: was a module-level script; now tests the wrapper against Jina's own
  `encode` on the unmerged model (cosine > 0.995, unit norm) and that other tasks are refused. Skips when the
  model isn't downloaded.
- `libs/cipher-orchestration/src/cipher/orchestration/embed_text.py`: `_embedder` stage between producer and
  consumer (its own `asyncio.Queue(maxsize=2)`); the consumer only builds and writes chunks. Spans are a
  `_Span` `TypedDict`.
  `_is_large_load` decides whether to drop the search indexes (see Gotchas).
- `libs/cipher-datastores/.../repositories/chunk_retrieval.py`: `estimated_row_count()` (`pg_class.reltuples`);
  `scored_chunk` typed.
- `libs/cipher-datastores/src/cipher/datastores/postgres/utils.py`: `affected_rows(result)`, the rows an
  UPDATE / DELETE changed, typed (`session.execute` returns a `Result` without `rowcount`).
- `analytics/clir/src/clir/api/deps.py`:
  - `AsyncTextEmbeddingModel` chunks and tokenizes with the model's raw Rust `tokenizers.Tokenizer`
    (`tokenizer.json`; same ids and chunks as the HF tokenizer, ~5× faster to chunk with) via
    `asyncio.to_thread`.
  - It keeps one `Batcher` per LoRA task. A batch's sequences run longest-first, in forward passes of at
    most `MAX_BATCH_TOKENS` (32,768) tokens.
  - `encode_passages` uses the same path. The unused `handle_batch` closure is gone.
- `analytics/setfitcv/src/setfitcv/api/deps.py`:
  - The `@batch` methods are plain `def`; they ran the model on the loop before.
  - Image decode, EXIF fix and preprocessing (`_pixels`) run in a worker thread.
  - Text batches are right-padded with `pad_sequence`. `torch.cat` crashed on texts of different token
    lengths whenever the batch size was > 1.
- `analytics/nerd/src/nerd/api/deps.py`: `AsyncNerdModel.infer_async` goes through a `Batcher` per threshold
  (up to `MAX_BATCH_TEXTS = 64` texts per `infer_batch` call); `infer_batch_async` unchanged.
- `analytics/face/src/face/model.py`:
  - `infer` passes `np.ascontiguousarray(rgb[..., ::-1])`. The reversed-channel view made OpenCV copy the
    whole image again for every face it aligned (49 ms per group photo).
  - `_get` embeds every face of a photo in one recognition call on CPU (`face_align.norm_crop` per face,
    then `get_feat` on the list); on a GPU it keeps InsightFace's per-face calls.
  - `det_size` typed `tuple[int, int]`; `sex` set as the `Sex` enum.
- `analytics/face/src/face/utils/align.py`: unused `align_and_crop` and its similarity-transform helpers
  and `convert_radians_to_degrees` removed (InsightFace aligns itself). `is_face_backwards` takes a `Mapping`.
- `libs/cipher-orchestration/src/cipher/orchestration/detect_faces.py`: the consumer does the database checks
  sequentially, then runs `INFER_CONCURRENCY` images through the model at once (`_detect`), then writes.
- `analytics/{clir,setfitcv}/src/*/settings.py`:
  - `TEXT_EMBEDDING_MAX_BATCH_SIZE` / `IMAGE_EMBEDDING_MAX_BATCH_SIZE` now default to 32 (was 1).
  - The wait defaults stay 0.
  - `protected_namespaces=()` (was a list, which is the wrong type).
- `analytics/clir/pyproject.toml`: `tokenizers`; `uv.lock` relocked (no version changes).

## Config, services, dependencies
The batch timeout means "how long a request may wait for others". At 0, a batch takes only the requests
that queued while the model was busy, so it adds no latency to a lone request. Raise it (a few ms) only on
a GPU under steady load.

## Order
Copy `batch.py`, then `clir/models/pytorch.py`, then the two `deps.py` and `settings.py` files. Only the
decorator form `@batch(max_batch_size=..., batch_wait_timeout_s=...)` is supported; a bare `@batch` must
become `@batch()`.

## Check it works
- `uv run --no-sync pytest libs/cipher-utils/tests/test_batch.py` → 8 passed.
- `POST /api/search/semantic` and `POST /api/images/search/text`, several at once → 200, with results.
- The startup log shows each model loaded once.

## Gotchas
- A HF fast tokenizer must not be shared across threads: it raises "Already borrowed" when its truncation
  or padding changes. A `deepcopy` per thread costs ~0.5 s (clir) per thread, so clir uses the raw Rust
  tokenizer instead (truncation set once, never changed), and CLIP tokenizes on the loop (77 tokens max,
  ~0.1 ms, less than a thread hop).
- Worker *processes* were tried and rejected: `langchain_text_splitters` imports transformers and torch, so
  each process takes 5.5 s and 826 MB to start.
- clir on a GPU is launch-bound for queries: a forward pass spent ~54 ms of CPU launching ~2,700 kernels
  against ~10 ms of GPU work (the unmerged LoRA layers tripled the matmuls; merging fixed that). Document
  chunks are compute-bound instead.
- Merge in float32, not bf16: bf16 merging drifts further (merged vs stored minimum cosine 0.9973 on a
  different sample, against 0.9988 for the adapter model on the same one).
- `embed-text` used to drop the chunk table's HNSW / tsvector / BM25 indexes before any run with pending work
  and rebuild them after, over every dataset's chunks: ~10 minutes on the dev database (1.2M chunks, 39 GB),
  even for 300 files. Now `_is_large_load` drops them only when the load should add at least
  `REBUILD_INDEXES_SHARE` (20%) of the table's rows (estimated from chunks per embedded file and the
  planner's row count, `estimated_row_count`); smaller loads insert into the live indexes (50 inserts with
  every index: 0.03 s committed). `ensure_schema` runs after every load with work, so an index an earlier
  run left dropped is rebuilt. 300 files, whole command on GPU: 27 s, down from 10+ minutes.
- `cipher embed-text` defaults to `--device cpu` (`TEXT_EMBEDDING_MODEL_DEVICE`): ~2.5 chunks/s. Pass
  `--device cuda` on a GPU box. The API's search models have their own setting, `SEARCH_MODEL_DEVICE` (default `cpu`).
- A batch function must return one result per item, in order; otherwise every caller gets a `ValueError`.
