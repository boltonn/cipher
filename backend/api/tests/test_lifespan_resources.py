"""Clients shared by every request open once at startup, close at shutdown, and don't stop an unconfigured API starting."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pyprompt.api import deps as prompt_deps
from pyprompt.api.deps import PromptRunnerDep

from cipher.api.deps import connections, github
from cipher.api.deps.access import DatasetAccess, get_dataset_access
from cipher.api.deps.connections import request_transaction
from cipher.api.deps.datastores import FileRepositoryDep
from cipher.api.deps.github import GithubClientDep, OptionalGithubClientDep
from cipher.api.routes.files import AccessibleFileDep
from cipher.api.settings import GithubConfig
from cipher.schemas.interaction.llm import LLMProvider, LLMSettings


def _github_app() -> FastAPI:
    app = FastAPI()

    @app.get("/client")
    async def client_id(client: GithubClientDep) -> int:
        return id(client._client)

    @app.get("/configured")
    async def is_configured(client: OptionalGithubClientDep) -> bool:
        return client is not None

    return app


def test_github_requests_share_one_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(github.settings, "github", GithubConfig(repo="example/repo", token="unused"))
    with TestClient(_github_app()) as client:
        assert client.get("/client").json() == client.get("/client").json()


def test_unconfigured_github_is_503_only_where_it_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(github.settings, "github", None)
    with TestClient(_github_app()) as client:
        assert client.get("/configured").json() is False
        assert client.get("/client").status_code == 503


def test_prompt_runner_starts_without_a_key_and_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    settings = prompt_deps.settings.model_copy(update={"llm": LLMSettings(provider=LLMProvider.OPENAI)})
    monkeypatch.setattr(prompt_deps, "settings", settings)
    closed = AsyncMock()
    monkeypatch.setattr(prompt_deps.PromptRunner, "aclose", closed)
    app = FastAPI()

    @app.get("/model")
    async def model(runner: PromptRunnerDep) -> str:
        return runner.model_name

    with TestClient(app) as client:
        assert client.get("/model").json() == settings.llm.model
        closed.assert_not_awaited()
    closed.assert_awaited_once()


@pytest.mark.parametrize("fails", [False, True])
def test_postgres_pool_closes_even_when_startup_fails(monkeypatch: pytest.MonkeyPatch, fails: bool) -> None:
    engine = MagicMock(dispose=AsyncMock())
    init = AsyncMock(side_effect=RuntimeError("no database") if fails else None)
    monkeypatch.setattr(connections, "get_async_engine_from_settings", lambda: engine)
    monkeypatch.setattr(connections, "init_db_from_settings", init)
    app = FastAPI(dependencies=[connections.PostgresEngineDep])
    if fails:
        with pytest.raises(RuntimeError, match="no database"), TestClient(app):
            pass
    else:
        with TestClient(app):
            engine.dispose.assert_not_awaited()
    engine.dispose.assert_awaited_once()


@pytest.mark.parametrize(("dataset_id", "status"), [("mine", 200), ("theirs", 403), (None, 404)])
def test_file_guard_runs_from_the_dependencies_list(dataset_id: str | None, status: int) -> None:
    file = MagicMock(dataset_id=dataset_id) if dataset_id else None
    app = FastAPI()
    app.dependency_overrides[request_transaction] = lambda: MagicMock(commit=AsyncMock())
    app.dependency_overrides[FileRepositoryDep.__metadata__[0].dependency] = lambda: MagicMock(
        get_file_by_id=AsyncMock(return_value=file)
    )
    app.dependency_overrides[get_dataset_access] = lambda: DatasetAccess(
        user=MagicMock(), dataset_ids=frozenset({"mine"})
    )

    @app.get("/files/{id}", dependencies=[AccessibleFileDep])
    async def guarded(id: str) -> str:
        return id

    # The overrides replace the repository and its transaction, so the lifespan's database connections aren't needed.
    assert TestClient(app).get("/files/some-file").status_code == status
