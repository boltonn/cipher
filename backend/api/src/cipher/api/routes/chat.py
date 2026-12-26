"""Chat transport: bridges the CIPHER agent to the frontend's Vercel AI SDK client.

All agent logic (tools, model providers, citation shaping) lives in
`cipher.api.agent`; this module only unpacks the request, builds the agent's
dependencies, and streams the run back.
"""

import json
import traceback
from collections.abc import AsyncIterator
from typing import Annotated

from clir.api.deps import TextEmbeddingModelDep
from face.api.deps import FaceModelDep
from fastapi import APIRouter, Form, Header, HTTPException, UploadFile
from pydantic_ai import DeferredToolRequests
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.ui.vercel_ai import VercelAIAdapter, VercelAIEventStream
from pydantic_ai.ui.vercel_ai.response_types import BaseChunk, ErrorChunk
from setfitcv.api.deps import ImageEmbeddingModelDep
from starlette.requests import Request
from starlette.responses import Response

from cipher.api.agent import (
    AVAILABLE_MODELS,
    ChatDeps,
    build_agent,
    build_model,
    can_build,
    resolve_llm_settings,
)
from cipher.api.agent.attachments import attachment_reading, typed_attachment
from cipher.api.agent.deps import ChatRepositoriesDep
from cipher.api.deps.access import DatasetAccessDep
from cipher.api.deps.authentication import AdminUserDep, CurrentUserDep
from cipher.api.deps.postgres import EnrichmentRunRepositoryDep
from cipher.api.services.local_llm import local_llm_status, require_local_llm, switch_local_llm
from cipher.api.settings import settings
from cipher.schemas.interaction.chat import AttachmentReading, ChatAutonomy, RelevanceJudgments
from cipher.schemas.interaction.llm import AgentConfig, LLMProvider, LocalLlmStatus, LocalLlmSwitch, ModelOption

router = APIRouter(prefix="/chat", tags=["chat"])


# Appended after the short message in an error chunk's `errorText`, ahead of the full
# traceback -- the frontend splits on this to show the short message with the trace collapsed.
TRACE_MARKER = "---TRACEBACK---"

agent = build_agent()


@router.get("/config")
def chat_config() -> AgentConfig:
    """Which models the server already holds a key for, so the UI only prompts when it must.

    `has_key` is recomputed per model: the server's single `LLM__API_KEY` is
    valid for its configured provider only, so picking another provider falls
    back to that provider's own env var (and reports `False` when neither is set).
    """
    models = [
        m.model_copy(update={"has_key": can_build(resolve_llm_settings(settings.llm, m.id))})
        for m in AVAILABLE_MODELS
        if m.provider != LLMProvider.LOCAL
    ]
    # The local entry is whatever model the configured local server hosts.
    local_model = settings.llm.model if settings.llm.provider == LLMProvider.LOCAL else None
    models += [
        m.model_copy(update={"has_key": True})
        if local_model is None or m.id == f"local:{local_model}"
        else ModelOption(
            id=f"local:{local_model}",
            provider=LLMProvider.LOCAL,
            label=f"{local_model.rsplit('/', 1)[-1]} (local)",
            has_key=True,
        )
        for m in AVAILABLE_MODELS
        if m.provider == LLMProvider.LOCAL
    ]
    return AgentConfig(
        has_server_key=can_build(settings.llm),
        models=models,
        default_model_id=f"{settings.llm.provider}:{settings.llm.model}",
    )


# The browser sends each attachment again with every later message of the chat: keep them modest.
MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024


@router.get(
    "/local-model",
    summary="Whether the local model is on",
    response_model=LocalLlmStatus,
    dependencies=[CurrentUserDep],
)
async def get_local_model(runs: EnrichmentRunRepositoryDep) -> LocalLlmStatus:
    """On, starting, off, or off limits while steps are running."""
    return await local_llm_status(runs)


@router.put(
    "/local-model",
    summary="Admin: turn the local model on or off",
    response_model=LocalLlmStatus,
    dependencies=[AdminUserDep],
)
async def set_local_model(switch: LocalLlmSwitch, runs: EnrichmentRunRepositoryDep) -> LocalLlmStatus:
    """Only where it shares a GPU with the pipeline (`LLM_SHARES_GPU`); 409 while steps are running."""
    return await switch_local_llm(runs, is_on=switch.is_on)


@router.post("/attachments/preview", summary="What chat will read from a file", response_model=AttachmentReading)
async def preview_attachment(
    file: UploadFile, model: Annotated[str | None, Form(description="The chat's `provider:model`")] = None
) -> AttachmentReading:
    """Read a file the analyst is about to attach, so its chip can say what the model will get before it's sent.

    Nothing is stored; the reading is cached by content, so the chat request that follows reuses it. How much of
    it goes with the message depends on `model`'s context window.
    """
    data = await file.read(MAX_ATTACHMENT_BYTES + 1)
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(
            status_code=413, detail="Files over 15 MB can't be attached to a chat; add them as a dataset."
        )
    attachment = typed_attachment(
        number=1,
        name=file.filename or "unnamed",
        media_type=file.content_type or "application/octet-stream",
        data=data,
    )
    return await attachment_reading(attachment, context_window=_context_window(model))


def _context_window(model_id: str | None) -> int | None:
    """The picked model's context window (its profile only: no key needed, nothing is called)."""
    llm_settings = resolve_llm_settings(settings.llm, model_id)
    try:
        return build_model(llm_settings.model_copy(update={"api_key": llm_settings.api_key or "unused"})).context_window
    except Exception:  # noqa: BLE001 -- an unknown model just gets the default share
        return None


class _TracebackVercelAIEventStream(VercelAIEventStream):
    """Appends a full traceback to the error chunk instead of pydantic_ai's default `str(error)`."""

    async def on_error(self, error: Exception) -> AsyncIterator[BaseChunk]:
        yield ErrorChunk(error_text=f"{_short_error(error)}\n\n{TRACE_MARKER}\n{error}\n\n{traceback.format_exc()}")


def _short_error(error: Exception) -> str:
    """One readable line for the banner; the raw provider payload stays in the traceback."""
    if not isinstance(error, ModelHTTPError):
        return str(error)
    body = error.body if isinstance(error.body, dict) else {}
    detail = body.get("error", body) if isinstance(body.get("error", body), dict) else {}
    message = str(detail.get("message") or error.message or "").split("\n")[0].strip()
    if error.status_code == 429:
        return f"{error.model_name} is out of quota or rate limited -- pick another model or retry shortly. {message}"
    if error.status_code >= 500:
        return f"{error.model_name} is unavailable right now (HTTP {error.status_code}) -- retry or pick another model."
    return f"{error.model_name} returned HTTP {error.status_code}: {message}"


class _TracebackVercelAIAdapter(VercelAIAdapter[ChatDeps, str]):
    def build_event_stream(self) -> _TracebackVercelAIEventStream:
        return _TracebackVercelAIEventStream(self.run_input, accept=self.accept)


@router.post("/")
async def chat(
    request: Request,
    access: DatasetAccessDep,
    repositories: ChatRepositoriesDep,
    embedding_model: TextEmbeddingModelDep,
    image_model: ImageEmbeddingModelDep,
    face_model: FaceModelDep,
    runs: EnrichmentRunRepositoryDep,
    x_api_key: str | None = Header(default=None),
) -> Response:
    """Stream a chat response, letting the agent call its tools to ground and cite its answer.

    The request body is the raw Vercel AI SDK payload (`model`, `datasetIds`,
    messages). Files attached to a message come inline as file parts; they stay with the chat
    (`agent/attachments.py`) and are never added to a dataset. The server uses its own configured key (`LLM__*`) by default;
    `x_api_key`, when sent, overrides it for this request only.

    `autonomy` ("guided", the default, or "auto") sets how often the agent stops to ask, and
    `relevance` carries which earlier sources the analyst judged relevant or not.
    `datasetIds` scopes the conversation; each must be one you can access (403 otherwise),
    and none means all of yours. The agent only ever sees content from that scope.
    """
    raw_body = await request.body()
    body = json.loads(raw_body)
    selected = body.get("datasetIds") or ([body["datasetId"]] if body.get("datasetId") else None)
    chat_access = access.narrow(selected)
    chat_access.restrict()  # the agent's knowledge reads (entities, graph, events) see only this scope too

    llm_settings = resolve_llm_settings(settings.llm, body.get("model"))
    if x_api_key and x_api_key.strip():
        llm_settings = llm_settings.model_copy(update={"api_key": x_api_key.strip()})
    if not can_build(llm_settings):
        raise HTTPException(
            status_code=401,
            detail=f"No API key configured for {llm_settings.provider}. Add one in the chat model settings.",
        )
    if llm_settings.provider == LLMProvider.LOCAL:
        await require_local_llm(runs)
    model = build_model(llm_settings)

    deps = ChatDeps(
        access=chat_access,
        **vars(repositories),
        embedding_model=embedding_model,
        image_model=image_model,
        autonomy=ChatAutonomy(body.get("autonomy") or ChatAutonomy.GUIDED),
        relevance=RelevanceJudgments.model_validate(body["relevance"]) if body.get("relevance") else None,
        face_model=face_model,
        # pyvllm's `llm` server takes one image per request (`--limit-mm-per-prompt`).
        max_images=1 if llm_settings.provider == LLMProvider.LOCAL else None,
    )

    run_input = VercelAIAdapter.build_run_input(raw_body)
    adapter = _TracebackVercelAIAdapter(agent=agent, run_input=run_input)
    # `ask_user` defers to the browser; the next request carries the answer and resumes the run.
    event_stream = adapter.run_stream(model=model, deps=deps, output_type=[str, DeferredToolRequests])
    return adapter.streaming_response(event_stream)
