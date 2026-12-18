"""FastAPI wrapper for pygraph: post an edge list, get every node's metrics back."""

from fastapi.concurrency import run_in_threadpool
from loguru import logger
from pydantic import Field

from cipher.schemas._base.base import BaseModel
from cipher.schemas.graph.analytics import GraphEdge, NodeMetrics
from cipher.utils.fastapi.health import ServiceHealthStatus, service_health
from cipher.utils.fastapi.info import ServiceInfo, get_package_info
from cipher.utils.fastapi.middleware import (
    log_middleware,
    python_exception_handler,
    validation_exception_handler,
)
from cipher.utils.fastapi.settings import BaseServiceSettings
from pygraph.analyze import AnalyzeConfig, analyze

settings = BaseServiceSettings()
service_info = get_package_info("pygraph")

try:
    import uvicorn
    from fastapi import FastAPI
    from fastapi.exceptions import RequestValidationError
    from fastapi.middleware.cors import CORSMiddleware
    from starlette.middleware.base import BaseHTTPMiddleware
except ImportError:
    logger.error("Failed to import uvicorn and/or fastapi. Install with `pip install uvicorn fastapi`")
    exit(1)


class AnalyzeRequest(BaseModel):
    edges: list[GraphEdge]
    config: AnalyzeConfig = Field(default_factory=AnalyzeConfig)


app = FastAPI(
    title=service_info.title,
    version=service_info.version,
    description=service_info.description,
    exception_handlers={
        RequestValidationError: validation_exception_handler,
        Exception: python_exception_handler,
    },
)
app.add_middleware(BaseHTTPMiddleware, dispatch=log_middleware(settings.log))
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"]
)


@app.get("/health")
async def health() -> ServiceHealthStatus:
    """Get the health status of the service."""
    return service_health.status


@app.get("/info")
async def info() -> ServiceInfo:
    """Get the service information."""
    return service_info


@app.post("/analyze")
async def analyze_edges(request: AnalyzeRequest) -> dict[str, NodeMetrics]:
    """Communities, centrality, layout and outlier scores for every node on the posted edges."""
    return await run_in_threadpool(analyze, request.edges, config=request.config)


def main():
    """Run the API server."""
    uvicorn.run("pygraph.api.main:app", host=settings.host, port=settings.port, reload=settings.reload)


if __name__ == "__main__":
    main()
