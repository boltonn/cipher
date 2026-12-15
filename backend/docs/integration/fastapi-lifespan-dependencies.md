# FastAPI lifespan dependencies: integration notes

**Built** 2026-12-15. How it works: [FastAPI lifespan dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).

## What it adds
No user-visible change. Startup resources (Postgres init, the Elasticsearch client, the datastore
registry and Neo4j, the text/image/face models, and each analytic service's model) are now FastAPI
lifespan dependencies, `Depends(fn, scope="lifespan")`, instead of `@asynccontextmanager` lifespans
that stored things on `app.state`. FastAPI builds each one once at startup, in dependency order, and
hands it to routes through the same `*Dep` aliases. Route guards in `dependencies=[...]` lists are
`Annotated` aliases now (`AdminUserDep`, `FaceAccessDep`, `MentionDep`, `OwnCommentDep`, `DatasetAccessDep`).

## Requires in the target
FastAPI ≥ 0.168 (lifespan dependencies came in 0.166, `Annotated` items in `dependencies=` in 0.167).
The upgrade also took Starlette from 1.3 to 1.10. No other features are needed.

## Data model
None.

## Files
Dependencies:
- `libs/cipher-utils/pyproject.toml`: `fastapi>=0.168.1` in the `fastapi` extra; `uv.lock` relocked.

Analytics: in each `analytics/<name>/src/<name>/api/deps.py` (clir, setfitcv, face, filetyper, nerd,
pygliner, pyprompt), the `model_lifespan(app)` / `runner_lifespan(app)` context manager and its
`get_*(request)` getter that read `request.app.state.<name>` are gone. In their place is one function
that yields (or returns) the model, plus the `*Dep` alias pointing at it with `scope="lifespan"`:
`text_embedding_model`, `image_embedding_model`, `face_model`, `filetyper_model`, `nerd_model`,
`pygliner_model`, `prompt_runner`. Each `api/main.py` drops `lifespan=` and the import.

API:
- `deps/elasticsearch.py`: `elasticsearch_lifespan` → `elasticsearch_client()` lifespan dependency
  (yields the client, or None when no repository uses Elasticsearch) + `ElasticsearchClientDep`.
  `get_message_repository` takes the client and raises 503 when it is None.
- `deps/postgres.py`: `postgres_lifespan` → `PostgresReadyDep` (lifespan dependency on `init_db_from_settings`).
- `deps/datastores.py`: `datastores_lifespan(app)` → `datastores(es_client, _postgres)` lifespan
  dependency + `DatastoresReadyDep`. `chunk_retrieval_repository(session, es_client=...)` takes the
  client instead of `request_app`. `repository_dependency` and `get_chunk_retrieval_repository` take
  `ElasticsearchClientDep` instead of `Request`. The module keeps `_es_client` / `_neo4j_driver`, set
  by the lifespan dependency, for code that builds sessions and graph repositories outside request
  injection (the write-through commit, `graph_repository`).
- `main.py`: the combined `lifespan` is gone. The app takes `dependencies=[DatastoresReadyDep]`, and
  `SCOPED = [DatasetAccessDep]`.
- `routes/faces.py`, `images.py`, `messages.py`: no `lifespan=` on the router. The model loads because
  a route asks for its `*Dep`.
- `routes/chat.py`: `face_model: FaceModelDep` instead of `getattr(request.app.state, "face_model", None)`.
- `deps/authentication.py`: `AdminOnly` removed. Use `dependencies=[AdminUserDep]` (files, datasets, admin).
- `routes/faces.py`: `FaceAccess` → `FaceAccessDep = Annotated[None, Depends(require_face)]`.
- `routes/mentions.py`: `dependencies=[MentionDep]`. `routes/comments.py`: `OwnCommentDep`.

Scripts: `scripts/benchmarks/eval_agent.py` calls `chunk_retrieval_repository(session, es_client=None)`.

## Config, services, dependencies
Only the FastAPI floor. Never run `uv sync --all-packages` on a mixed CPU/GPU env. Relock with `uv lock
--upgrade-package fastapi`, then install the locked `fastapi` and `starlette` versions with `uv pip install`.

## Order
1. Raise the FastAPI floor, relock, install.
2. Port the analytic `deps.py` + `main.py` files (each service still runs standalone).
3. Port `deps/elasticsearch.py`, `deps/postgres.py`, `deps/datastores.py`, then `main.py` and the routers.
4. Swap the `dependencies=[...]` guards to their aliases.

## Check it works
- `cipher-serve` log at startup: `datastore postgres: ...`, then `✅ Text embedding model loaded.`,
  `✅ Image embedding model loaded.`, `✅ InsightFace model loaded.` (once each), then `Application startup complete.`
- `POST /api/search/semantic {"query": "..."}` and `POST /api/images/search/text {"query": "..."}` → 200 with results.
- `GET /api/faces/nope`, `DELETE /api/mentions/nope`, `PATCH /api/comments/nope` → 404. `GET /api/admin/users`
  as a non-admin (`X-User-Id`) → 403.
- `/api/openapi.json`: guard dependencies add no extra parameters (`/faces/{id}` lists only `id`).

## Gotchas
- A lifespan dependency is built only if some route (or the app's `dependencies=`) uses it. Startup-only
  work with no route that reads it goes in `FastAPI(dependencies=[...])`, like `DatastoresReadyDep`.
- A lifespan dependency can depend only on other lifespan dependencies (no `Request`, headers or params).
- In tests, run the lifespan (`with TestClient(app) as client:`). Without it a lifespan dependency
  raises "was not initialized". `httpx.ASGITransport` alone does not run the lifespan.
- `FastAPI(root_path="/api")` now warns that it is deprecated. It was left in place on purpose: the
  suggested `--root-path /api` (uvicorn) prepends the prefix to every path. The frontend calls
  `http://localhost:8000/api/...` directly, so that would make `/api/api/...` and every route would 404.
  Moving off it means mounting the routes under an `/api` prefix instead.
