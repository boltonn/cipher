from pathlib import Path

import uvicorn
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi_offline import FastAPIOffline
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

from cipher.api.deps.access import DatasetAccessDep
from cipher.api.deps.datastores import DatastoresReadyDep
from cipher.api.routes import (
    admin,
    chat,
    comments,
    datasets,
    documents,
    emails,
    enrichments,
    entities,
    events,
    faces,
    files,
    graph,
    identity_documents,
    images,
    locations,
    mention_relationships,
    mentions,
    organizations,
    persons,
    runs,
    search,
    tables,
    tags,
    translations,
    users,
)
from cipher.api.settings import Settings
from cipher.schemas._base.exceptions import (
    BackendNotImplementedError,
    EntityAlreadyExistsError,
    EntityNotFoundError,
    MergeConflictError,
)
from cipher.utils.fastapi.health import ServiceHealthStatus, service_health
from cipher.utils.fastapi.info import ServiceInfo, get_package_info
from cipher.utils.fastapi.middleware import (
    QueryCaseMiddleware,
    backend_not_implemented_handler,
    entity_exists_handler,
    entity_not_found_handler,
    http_exception_handler,
    log_middleware,
    merge_conflict_handler,
    python_exception_handler,
    validation_exception_handler,
)

settings = Settings()
service_info = get_package_info(name="cipher-api")


app = FastAPIOffline(
    title="Cipher Backend API",
    version=service_info.version,
    description=service_info.description,
    root_path="/api",
    # Startup (Postgres, Elasticsearch, Neo4j, chunk store) runs as lifespan dependencies; the models
    # load the same way, once, because routes ask for them (e.g. TextEmbeddingModelDep).
    dependencies=[DatastoresReadyDep],
)
app.add_middleware(BaseHTTPMiddleware, dispatch=log_middleware)
app.add_middleware(QueryCaseMiddleware)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(EntityAlreadyExistsError, entity_exists_handler)
app.add_exception_handler(EntityNotFoundError, entity_not_found_handler)
app.add_exception_handler(BackendNotImplementedError, backend_not_implemented_handler)
app.add_exception_handler(MergeConflictError, merge_conflict_handler)
app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(Exception, python_exception_handler)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # pdf.js only fetches byte ranges when it can read these cross-origin (GET /files/{id}/view)
    expose_headers=["Accept-Ranges", "Content-Range", "Content-Length", "Content-Disposition"],
)

# Every route runs with the caller's dataset access applied to its Postgres transactions
# (row-level security on knowledge rows), so none can forget it. See deps/access.py.
SCOPED = [DatasetAccessDep]

app.include_router(chat.router, dependencies=SCOPED)
app.include_router(documents.router, dependencies=SCOPED)
app.include_router(emails.router, dependencies=SCOPED)
app.include_router(runs.router, dependencies=SCOPED)
app.include_router(datasets.router, dependencies=SCOPED)
app.include_router(enrichments.router, dependencies=SCOPED)
app.include_router(files.router, dependencies=SCOPED)
app.include_router(images.router, dependencies=SCOPED)
app.include_router(locations.router, dependencies=SCOPED)
app.include_router(search.router, dependencies=SCOPED)
# app.include_router(messages.router)
app.include_router(users.router, dependencies=SCOPED)
app.include_router(admin.router, dependencies=SCOPED)
app.include_router(tags.router, dependencies=SCOPED)
app.include_router(faces.router, dependencies=SCOPED)
app.include_router(persons.router, dependencies=SCOPED)
app.include_router(entities.router, dependencies=SCOPED)
app.include_router(organizations.router, dependencies=SCOPED)
app.include_router(graph.router, dependencies=SCOPED)
app.include_router(mentions.router, dependencies=SCOPED)
app.include_router(mention_relationships.router, dependencies=SCOPED)
app.include_router(events.router, dependencies=SCOPED)
app.include_router(comments.router, dependencies=SCOPED)
app.include_router(tables.router, dependencies=SCOPED)
app.include_router(translations.router, dependencies=SCOPED)
app.include_router(identity_documents.router, dependencies=SCOPED)
static_path = Path(__file__).parent / "assets"
app.mount(f"/{static_path.name}", StaticFiles(directory=static_path), name="static")


@app.get("/logo.png", include_in_schema=False)
async def favicon():
    """Serve the logo image."""
    return FileResponse(str(static_path / "logo.png"))


@app.get("/health")
async def health() -> ServiceHealthStatus:
    """Health check endpoint."""
    return service_health.status


@app.get("/info")
async def info() -> ServiceInfo:
    """Service information endpoint."""
    return service_info


@app.get("/hello-world")
async def hello_world() -> str:
    """Simple hello world endpoint."""
    return "Hello, World!"


def main():
    """Run the Uvicorn server."""
    kwargs = {"log_config": None} if settings.log.to_json else {}
    uvicorn.run(
        "cipher.api.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.reload,
        proxy_headers=True,  # ✅ NOTE: This is required for X-Forwarded-* headers or else frontend will throw http error
        forwarded_allow_ips="*",  # ✅ Trust all proxies (or restrict to ingress IP)
        **kwargs,
    )


if __name__ == "__main__":
    main()
