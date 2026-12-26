# FastAPI lifespan dependencies: integration notes

**Built** 2026-12-15, extended 2026-12-25 (Postgres pool shutdown, GitHub and LLM clients, path guards). How it works: [FastAPI lifespan dependencies](https://fastapi.tiangolo.com/advanced/lifespan/).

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

## One transaction per request
Everything a request writes is saved together or not at all. Before, each repository method committed, so an
error partway through a route left half its work behind.

- **Repositories never commit.** They `flush()` or execute; `chunk_retrieval.ensure_schema`, which builds search
  indexes one at a time, is the only exception. `api/tests/test_request_transaction.py` fails if another appears.
- **The request commits**, once, before the response is sent: `RequestTransactionDep`
  (`Depends(..., scope="function")`). If the route raises, nothing is saved.
- **All of a request's repositories share one session** (`SessionDep`), so a request uses one connection. Search
  overview's text and image searches take a `ParallelSessionDep` each; chat reads through a `StreamSessionDep`,
  which stays open while the answer streams.
- **Routes never see a session.** Most don't mention the transaction. One that must save early calls
  `await transaction.commit()`; one that must wait for the save calls `transaction.after_commit(...)` (clearing the
  dataset-access cache). Pipeline functions that need a session are injected as services (`deps/services.py`).
- **Pipeline steps commit themselves**, once per file, batch or entity, so a stopped step loses at most that one.
- **A duplicate** raises `EntityAlreadyExistsError` from the repository: `ON CONFLICT DO NOTHING` for an insert, a
  check first for an update.
- Neo4j and files on disk can't join a Postgres transaction. Uploads are copied first, so a failed request can
  leave unused files but never missing ones.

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
  (`get_async_engine_from_settings`), `init_db_from_settings`, `postgres_engine` + `PostgresEngineDep` (creates the tables, closes the pool at shutdown), the projecting
  session (`projected_session`, `get_session(stores)` for startup/background tasks/scripts), the
  `datastores` lifespan dependency + `DatastoresDep`, `RequestTransactionDep` and `SessionDep`
  (see "One transaction per request" below).
- `deps/elasticsearch.py`: `elasticsearch_lifespan` → `elasticsearch_client()` lifespan dependency
  (yields the client, or None when no repository uses Elasticsearch) + `ElasticsearchClientDep`.
- `deps/postgres.py`: the engine, `get_session`, `init_db_from_settings` and `postgres_lifespan` moved
  to `connections.py`. Each `get_*_repository()` is `async def get_x(session: SessionDep) -> Repo`.
  `get_graph_repository` also takes `DatastoresDep`.
- `deps/datastores.py`: no module globals and no lifespan. `repository_dependency`,
  `get_graph_repository` and `get_chunk_retrieval_repository` take `SessionDep` + `DatastoresDep`;
  `Parallel*RepositoryDep` (search overview) take `ParallelSessionDep`.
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
- `routes/files.py` (`PUT /files/{id}/text`): `TextEditorService` (`deps/services.py`) runs `correct_text` on the request's session with a chunk
  store built on it, instead of `chunk_datastore.session` (Postgres-only).
- `deps/authentication.py`: `AdminOnly` removed. Use `dependencies=[AdminUserDep]` (files, datasets, admin).
- `deps/github.py`: `github_client()` lifespan dependency (one HTTP client, or None when unconfigured) +
  `OptionalGithubClientDep`; `GithubClientDep` adds the 503.
- `routes/files.py`, `translations.py`: `runner: PromptRunnerDep` (from `pyprompt.api.deps`) replaces the
  `_runner()` module globals. `PromptRunner` builds its default client on first use, so the API starts without
  an LLM key; `prompt_runner` closes the clients at shutdown.
- Path guards are aliases, not calls in the route body: `AccessibleFileDep` (`files.py`), `ImageAccessDep`,
  `OrganizationAccessDep`, `AccessibleMappingDep` (`tables.py`). Take the value (`file: AccessibleFileDep`) or list
  it in `dependencies=[...]`. `AccessibleFileDep` commits, so a route that goes on to wait on an LLM holds no connection.
- `routes/{chat,runs,tags}.py`: users injected but never read moved to `dependencies=[...]`.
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
- A lifespan dependency runs for every start of the API, so it must not fail on an optional integration that
  isn't configured: yield None, or connect on first use.
- In tests, run the lifespan (`with TestClient(app) as client:`). Without it a lifespan dependency
  raises "was not initialized". `httpx.ASGITransport` alone does not run the lifespan.
- Never run two queries at once on `SessionDep`: a session takes one at a time. Parallel queries each need a
  `ParallelSessionDep` (see `Parallel*RepositoryDep`).
- A request that holds a connection while it waits for another can deadlock the pool. Call
  `await transaction.commit()` before waiting on an LLM, a file copy or another session.
- Code outside request injection gets no Elasticsearch projection unless it passes the `Datastores`:
  `get_session(stores)`. Plain `get_session()` (scripts) writes Postgres only.
- Don't swap the `/api` prefix for uvicorn's `--root-path /api`. That prepends the prefix to every path,
  and the frontend calls `http://host:8000/api/...` directly, so every route would 404 as `/api/api/...`.
