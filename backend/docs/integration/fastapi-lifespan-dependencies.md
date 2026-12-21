# FastAPI lifespan dependencies: integration notes

**Built** 2026-12-15. How it works: [FastAPI lifespan dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).

## What it adds
No user-visible change. Startup resources (Postgres init, the Elasticsearch client, the datastore
registry and Neo4j, the text/image/face models, and each analytic service's model) are FastAPI
lifespan dependencies, `Depends(fn, scope="lifespan")`, instead of `@asynccontextmanager` lifespans
that stored things on `app.state` or in module globals. FastAPI builds each one once at startup, in
dependency order, and hands it to routes through `*Dep` aliases. Each repository dependency gets its
session from `SessionDep`. Route guards in `dependencies=[...]` lists are `Annotated` aliases
(`AdminUserDep`, `FaceAccessDep`, `MentionDep`, `OwnCommentDep`, `DatasetAccessDep`). The API serves its
routes, docs and static files under an `/api` router prefix instead of the deprecated `root_path`.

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
`pygliner_model`, `prompt_runner`. Each `api/main.py` drops `lifespan=` and passes its handlers as
`FastAPI(exception_handlers={...})` (typed) instead of `app.add_exception_handler(...)`.

API:
- `deps/connections.py` (new, copy whole): `Datastores` (ES client + Neo4j driver), the engine
  (`get_async_engine_from_settings`), `init_db_from_settings` + `PostgresReadyDep`, the projecting
  session (`projected_session`, `get_session(stores)` for startup/background tasks/scripts), the
  `datastores` lifespan dependency + `DatastoresDep`, and `SessionDep` (`Depends(new_session, use_cache=False)`:
  every repository still gets a session of its own).
- `deps/elasticsearch.py`: `elasticsearch_lifespan` → `elasticsearch_client()` lifespan dependency
  (yields the client, or None when no repository uses Elasticsearch) + `ElasticsearchClientDep`.
- `deps/postgres.py`: the engine, `get_session`, `init_db_from_settings` and `postgres_lifespan` moved
  to `connections.py`. Each `get_*_repository()` is `async def get_x(session: SessionDep) -> Repo`.
  `get_graph_repository` also takes `DatastoresDep`.
- `deps/datastores.py`: no module globals and no lifespan. `repository_dependency`,
  `get_graph_repository` and `get_chunk_retrieval_repository` take `SessionDep` + `DatastoresDep`.
  The builders they call, `graph_repository(session, *, stores)` and
  `chunk_retrieval_repository(session, *, stores)`, live in `connections.py` (the `datastores` lifespan
  dependency builds the chunk store with them, and `datastores.py` imports `connections.py`).
- `deps/access.py` (`get_dataset_access`), `deps/authentication.py` (`get_current_user`),
  `routes/enrichments.py` (`run_enrichment` → background task): take `DatastoresDep` and open
  `get_session(stores)` where they used a bare `get_session()`.
- `main.py`: no combined `lifespan`, no `root_path`. `API_PREFIX = "/api"`; every router is included
  into `api = APIRouter(prefix=API_PREFIX)` (health/info too), then `app.include_router(api)`. Docs
  URLs (`docs_url`, `redoc_url`, `openapi_url`, `swagger_ui_oauth2_redirect_url`, `static_url`) and the
  `assets` mount carry the prefix. The app takes `dependencies=[DatastoresDep]`, `SCOPED = [DatasetAccessDep]`.
  The `/logo.png` route is gone (the file never existed; it returned 500).
- `routes/faces.py`, `images.py`: no `lifespan=` on the router. The model loads because
  a route asks for its `*Dep`.
- `routes/chat.py`: `face_model: FaceModelDep` instead of `getattr(request.app.state, "face_model", None)`.
- `routes/files.py` (`PUT /files/{id}/text`): `correct_text` gets one `SessionDep` session and a chunk
  store built on it, instead of `chunk_datastore.session` (Postgres-only).
- `deps/authentication.py`: `AdminOnly` removed. Use `dependencies=[AdminUserDep]` (files, datasets, admin).
- `routes/faces.py`: `FaceAccess` → `FaceAccessDep = Annotated[None, Depends(require_face)]`.
- `routes/mentions.py`: `dependencies=[MentionDep]`. `routes/comments.py`: `OwnCommentDep`.
- `routes/{entities,events,mentions,mention_relationships,organizations}.py`: `**_BY_ALIAS` removed
  (`response_model_by_alias` already defaults to True).

Bugs fixed on the way (port them too):
- `base/retrieval.py` + Elasticsearch `chunk_retrieval.py`: `delete_by_dataset_id` is on the interface
  and the Elasticsearch store (dataset delete crashed on that backend).
- `base/entity.py`: `search_by_name` declares `exclude_selectors` (both stores already took it).
- `routes/organizations.py`: a skipped sub-organization is `SubUnitSkipped(entity_id=...)` (was `organization_id=`, a 500).
- `routes/files.py` filetype correction: `mime_type` falls back to `application/octet-stream` (column is NOT NULL).
- `clir/api/deps.py`: `AsyncTextEmbeddingModel.infer(task="retrieval")` by default (was None).
- `pyxberg/config.py` (new) `extraction_config(*, disable_ocr, ocr, pages)`: sets `disable_ocr` on the built
  `ExtractionConfig`, since kreuzberg's stub (4.9.9-4.10.4) leaves it out of `__init__` and `ocr=None` still
  runs OCR. Used by pyxberg's API and CLI and `cipher.orchestration.ocr`; `extract_documents.py` builds its
  configs with keyword arguments in place of an untyped dict.

Scripts: `scripts/benchmarks/eval_agent.py`, `eval_agent_routing.py`, `seed_entities_demo.py` import
`get_session` from `cipher.api.deps.connections`; `eval_agent.py` passes `stores=Datastores()`.

## Config, services, dependencies
Only the FastAPI floor. Never run `uv sync --all-packages` on a mixed CPU/GPU env. Relock with `uv lock
--upgrade-package fastapi`, then install the locked `fastapi` and `starlette` versions with `uv pip install`.

## Order
1. Raise the FastAPI floor, relock, install.
2. Port the analytic `deps.py` + `main.py` files (each service still runs standalone).
3. Add `deps/connections.py`; port `deps/elasticsearch.py`, `deps/postgres.py`, `deps/datastores.py`,
   `deps/access.py`, `deps/authentication.py`, then `main.py` and the routers.
4. Swap the `dependencies=[...]` guards to their aliases.

## Check it works
- `cipher-serve` log at startup: no `root_path` deprecation warning; `datastore postgres: ...`, then
  `✅ Text embedding model loaded.`, `✅ Image embedding model loaded.`, `✅ InsightFace model loaded.`
  (once each), then `Application startup complete.`
- `GET /api/docs`, `/api/openapi.json`, `/api/static-offline-docs/swagger-ui-bundle.js` → 200; `GET /health`
  (no prefix) → 404.
- `POST /api/search/semantic {"query": "..."}` and `POST /api/images/search/text {"query": "..."}` → 200 with results.
- `GET /api/faces/nope`, `DELETE /api/mentions/nope`, `PATCH /api/comments/nope` → 404. `GET /api/admin/users`
  as a non-admin (`X-User-Id`) → 403; `GET /api/datasets` as that user → 200.
- `/api/openapi.json`: guard dependencies add no extra parameters (`/api/faces/{id}` lists only `id`).

## Gotchas
- A lifespan dependency is built only if some route (or the app's `dependencies=`) uses it. Startup-only
  work with no route that reads it goes in `FastAPI(dependencies=[...])`, like `DatastoresDep`.
- A lifespan dependency can depend only on other lifespan dependencies (no `Request`, headers or params).
- In tests, run the lifespan (`with TestClient(app) as client:`). Without it a lifespan dependency
  raises "was not initialized". `httpx.ASGITransport` alone does not run the lifespan.
- `SessionDep` must keep `use_cache=False`. Cached, every repository in a request would share one
  session, and one repository's commit would end another's transaction.
- Code outside request injection gets no Elasticsearch projection unless it passes the `Datastores`:
  `get_session(stores)`. Plain `get_session()` (scripts) writes Postgres only.
- Don't swap the `/api` prefix for uvicorn's `--root-path /api`. That prepends the prefix to every path,
  and the frontend calls `http://host:8000/api/...` directly, so every route would 404 as `/api/api/...`.
