from pathlib import Path
from typing import Any

import uvicorn
from clir.api.deps import settings as text_model_settings
from fastapi import APIRouter, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi_offline import FastAPIOffline
from pydantic.json_schema import models_json_schema
from setfitcv.api.deps import settings as image_model_settings
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

from cipher.api.deps.access import DatasetAccessDep
from cipher.api.deps.connections import DatastoresDep
from cipher.api.routes import (
    admin,
    chat,
    comments,
    datasets,
    emails,
    emblems,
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
    start,
    tables,
    tags,
    translations,
    users,
)
from cipher.api.settings import settings
from cipher.schemas._base.exceptions import (
    BackendNotImplementedError,
    EntityAlreadyExistsError,
    EntityNotFoundError,
    MergeConflictError,
)
from cipher.schemas.graph.group import Group
from cipher.schemas.graph.organization import Organization
from cipher.schemas.graph.selector import Selector
from cipher.schemas.graph.vehicle import Vehicle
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

service_info = get_package_info(name="cipher-api")
# Search embeds one query at a time; the GPU is left to the pipeline and the LLM unless SEARCH_MODEL_DEVICE says so.
text_model_settings.model_device = settings.search_model_device
image_model_settings.device = settings.search_model_device
# Every route, the docs and the static files live under /api (the frontend calls http://host:8000/api/...).
API_PREFIX = "/api"

# Entity detail rows reach the frontend inside an untyped `detail` dict, so no route names these models.
ENTITY_DETAIL_MODELS = (Organization, Selector, Group, Vehicle)


app = FastAPIOffline(
    title="Cipher Backend API",
    version=service_info.version,
    description=service_info.description,
    docs_url=f"{API_PREFIX}/docs",
    redoc_url=f"{API_PREFIX}/redoc",
    openapi_url=f"{API_PREFIX}/openapi.json",
    swagger_ui_oauth2_redirect_url=f"{API_PREFIX}/docs/oauth2-redirect",
    static_url=f"{API_PREFIX}/static-offline-docs",
    # Startup (Postgres, Elasticsearch, Neo4j, chunk store) runs as lifespan dependencies; the models
    # load the same way, once, because routes ask for them (e.g. TextEmbeddingModelDep).
    dependencies=[DatastoresDep],
    exception_handlers={
        RequestValidationError: validation_exception_handler,
        EntityAlreadyExistsError: entity_exists_handler,
        EntityNotFoundError: entity_not_found_handler,
        BackendNotImplementedError: backend_not_implemented_handler,
        MergeConflictError: merge_conflict_handler,
        StarletteHTTPException: http_exception_handler,
        Exception: python_exception_handler,
    },
)
app.add_middleware(BaseHTTPMiddleware, dispatch=log_middleware(settings.log))
app.add_middleware(QueryCaseMiddleware)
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
api = APIRouter(prefix=API_PREFIX)

api.include_router(chat.router, dependencies=SCOPED)
api.include_router(emails.router, dependencies=SCOPED)
api.include_router(runs.router, dependencies=SCOPED)
api.include_router(start.router, dependencies=SCOPED)
api.include_router(datasets.router, dependencies=SCOPED)
api.include_router(enrichments.router, dependencies=SCOPED)
api.include_router(files.router, dependencies=SCOPED)
api.include_router(images.router, dependencies=SCOPED)
api.include_router(locations.router, dependencies=SCOPED)
api.include_router(search.router, dependencies=SCOPED)
api.include_router(users.router, dependencies=SCOPED)
api.include_router(admin.router, dependencies=SCOPED)
api.include_router(tags.router, dependencies=SCOPED)
api.include_router(faces.router, dependencies=SCOPED)
api.include_router(emblems.router, dependencies=SCOPED)
api.include_router(persons.router, dependencies=SCOPED)
api.include_router(entities.router, dependencies=SCOPED)
api.include_router(organizations.router, dependencies=SCOPED)
api.include_router(graph.router, dependencies=SCOPED)
api.include_router(mentions.router, dependencies=SCOPED)
api.include_router(mention_relationships.router, dependencies=SCOPED)
api.include_router(events.router, dependencies=SCOPED)
api.include_router(comments.router, dependencies=SCOPED)
api.include_router(tables.router, dependencies=SCOPED)
api.include_router(translations.router, dependencies=SCOPED)
api.include_router(identity_documents.router, dependencies=SCOPED)
static_path = Path(__file__).parent / "assets"
app.mount(f"{API_PREFIX}/{static_path.name}", StaticFiles(directory=static_path), name="static")


@api.get("/health")
async def health() -> ServiceHealthStatus:
    """Health check endpoint."""
    return service_health.status


@api.get("/info")
async def info() -> ServiceInfo:
    """Service information endpoint."""
    return service_info


@api.get("/hello-world")
async def hello_world() -> str:
    """Simple hello world endpoint."""
    return "Hello, World!"


@api.get("/map/world.pmtiles", include_in_schema=False)
async def world_map() -> FileResponse:
    """The offline map, which browsers read a few ranges of at a time."""
    if settings.map_file is None or not (path := settings.map_file.expanduser()).is_file():
        raise HTTPException(status_code=404, detail="No offline map on this computer (MAP_FILE)")
    # A browser holding pieces of an earlier map would be sent the whole new one
    return FileResponse(path, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})


app.include_router(api)
_route_openapi = app.openapi


def openapi_with_entity_details() -> dict[str, Any]:
    """The routes' OpenAPI schema plus `ENTITY_DETAIL_MODELS`, for the docs page's schema browser."""
    if app.openapi_schema is None:
        _, definitions = models_json_schema(
            [(model, "serialization") for model in ENTITY_DETAIL_MODELS],
            ref_template="#/components/schemas/{model}",
        )
        components = _route_openapi().setdefault("components", {}).setdefault("schemas", {})
        for name, definition in definitions.get("$defs", {}).items():
            components.setdefault(name, definition)
    return _route_openapi()


app.openapi = openapi_with_entity_details  # ty: ignore[invalid-assignment]  # FastAPI's documented override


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
