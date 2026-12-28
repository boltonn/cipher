"""A request is one transaction: every repository shares its session, and it is saved as a whole or not at all."""

import ast
import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

import cipher.api.routes as routes
import cipher.datastores.postgres.repositories as repositories
from cipher.api.deps import connections
from cipher.api.deps.connections import Datastores, RequestTransactionDep, StreamSessionDep, datastores
from cipher.api.deps.datastores import (
    EntityRepositoryDep,
    FileRepositoryDep,
    ParallelChunkRetrievalRepositoryDep,
    ParallelImageRepositoryDep,
)
from cipher.api.services import global_search
from cipher.schemas.interaction.global_search import Lane, LaneName, LaneStatus


def _app() -> FastAPI:
    app = FastAPI()
    app.dependency_overrides[datastores] = lambda: Datastores()  # noqa: PLW0108 -- FastAPI would read the class's fields as parameters
    return app


def _session_id(repository: object) -> int:
    return id(cast(AsyncSession, getattr(repository, "session")))  # noqa: B009 -- not on the interface


class _Session:
    """Stands in for a database session, writing down what happens to it."""

    def __init__(self, log: list[str]) -> None:
        self.log = log

    def in_transaction(self) -> bool:
        return True

    async def commit(self) -> None:
        self.log.append("commit")


@pytest.fixture
def log(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    events: list[str] = []

    @asynccontextmanager
    async def get_session(stores: Datastores) -> AsyncGenerator[_Session]:
        try:
            yield _Session(events)
        finally:
            events.append("close")

    monkeypatch.setattr(connections, "get_session", get_session)
    return events


def test_reads_and_writes_share_a_session_and_parallel_searches_do_not(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = create_async_engine("postgresql+asyncpg://unused@localhost/unused")  # never connected
    monkeypatch.setattr(connections, "get_async_engine_from_settings", lambda: engine)
    app = _app()

    @app.get("/sessions")
    async def sessions(
        files: FileRepositoryDep,
        entities: EntityRepositoryDep,
        writes: FileRepositoryDep,
        chunks: ParallelChunkRetrievalRepositoryDep,
        images: ParallelImageRepositoryDep,
    ) -> list[int]:
        return [_session_id(repository) for repository in (files, entities, writes, chunks, images)]

    with TestClient(app) as client:
        read, also_read, write, *own = client.get("/sessions").json()
    assert read == also_read == write
    assert len({read, *own}) == 3


def test_a_request_commits_before_its_response_and_then_runs_what_waited(log: list[str]) -> None:
    app = _app()

    @app.get("/write")
    async def write(transaction: RequestTransactionDep) -> StreamingResponse:
        transaction.after_commit(lambda: log.append("after commit"))

        async def body() -> AsyncGenerator[str]:
            log.append("response")
            yield "ok"

        return StreamingResponse(body())

    with TestClient(app) as client:
        assert client.get("/write").status_code == 200
    assert log == ["commit", "after commit", "close", "response"]


def test_an_error_saves_nothing(log: list[str]) -> None:
    app = _app()

    @app.get("/fail")
    async def fail(transaction: RequestTransactionDep) -> None:
        transaction.after_commit(lambda: log.append("after commit"))
        raise HTTPException(status_code=409)

    with TestClient(app) as client:
        assert client.get("/fail").status_code == 409
    assert log == ["close"]


def test_a_failed_commit_is_never_reported_as_success(log: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_Session, "commit", AsyncMock(side_effect=RuntimeError("database gone")))
    app = _app()

    @app.get("/write")
    async def write(transaction: RequestTransactionDep) -> str:
        return "saved"

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/write").status_code == 500


def test_a_stream_session_stays_open_until_the_stream_ends(log: list[str]) -> None:
    app = _app()

    @app.get("/stream")
    async def stream(session: StreamSessionDep) -> StreamingResponse:
        async def body() -> AsyncGenerator[str]:
            log.append("response")
            yield "ok"

        return StreamingResponse(body())

    with TestClient(app) as client:
        assert client.get("/stream").text == "ok"
    assert log == ["response", "close"]


@pytest.mark.parametrize(("delay", "status"), [(0, LaneStatus.EMPTY), (1, LaneStatus.TIMEOUT)])
async def test_a_search_lane_gives_its_connection_back(
    monkeypatch: pytest.MonkeyPatch, delay: float, status: LaneStatus
) -> None:
    release = AsyncMock()
    monkeypatch.setattr(global_search, "end_transactions", release)
    repository = object()

    async def lane() -> Lane:
        await asyncio.sleep(delay)
        return Lane()

    result = await global_search._timed(lane(), 0.01, LaneName.FILES, repository=repository)
    assert result.status == status
    release.assert_awaited_once_with(repository)


def _modules(package: object) -> list[Path]:
    return sorted(Path(cast(str, getattr(package, "__file__"))).parent.glob("*.py"))  # noqa: B009


@pytest.mark.parametrize("path", _modules(repositories), ids=lambda path: path.stem)
def test_repositories_never_commit(path: Path) -> None:
    """Whoever starts the work commits it; only building search indexes, one at a time, is its own transaction."""
    committing = {
        function.name
        for function in ast.walk(ast.parse(path.read_text()))
        if isinstance(function, ast.AsyncFunctionDef)
        for call in ast.walk(function)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr in {"commit", "rollback"}
    }
    assert committing <= {"ensure_schema"}


@pytest.mark.parametrize("path", _modules(routes), ids=lambda path: path.stem)
def test_routes_never_see_a_session(path: Path) -> None:
    """A route works through repositories, so changing a repository's backend never changes the route."""
    tree = ast.parse(path.read_text())
    attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    imported = {
        (node.module or "", alias.name)
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    assert "session" not in attributes
    assert not {name for module, name in imported if module.startswith("sqlalchemy") or name.endswith("SessionDep")}
