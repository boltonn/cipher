"""The local LLM's on/off switch, for a machine where it shares the only GPU with the pipeline (`LLM_SHARES_GPU`)."""

import asyncio

from fastapi import HTTPException, status
from pyvllm.models import MODELS
from pyvllm.server import is_healthy, running_pid, start, stop

from cipher.api.settings import settings
from cipher.datastores.postgres.repositories.enrichment_run import PostgresEnrichmentRunRepository
from cipher.schemas.interaction.llm import LLMProvider, LocalLlmState, LocalLlmStatus

_LLM = MODELS["llm"]
_WHY_NOT = {
    LocalLlmState.PROCESSING: "The assistant is off while files are being processed.",
    LocalLlmState.STARTING: "The assistant is still starting. Try again in a moment.",
    LocalLlmState.OFF: "The assistant is off. Turn it on first.",
}


async def local_llm_status(runs: PostgresEnrichmentRunRepository) -> LocalLlmStatus:
    """Whether the local LLM can be used now. Always on when it has a GPU of its own, or the LLM is hosted."""
    if not settings.llm_shares_gpu or settings.llm.provider != LLMProvider.LOCAL:
        return LocalLlmStatus(is_switchable=False, state=LocalLlmState.ON)
    if await runs.is_processing():
        state = LocalLlmState.PROCESSING
    elif await asyncio.to_thread(is_healthy, _LLM):
        state = LocalLlmState.ON
    else:
        state = LocalLlmState.STARTING if running_pid(_LLM) else LocalLlmState.OFF
    return LocalLlmStatus(is_switchable=True, state=state)


async def switch_local_llm(runs: PostgresEnrichmentRunRepository, *, is_on: bool) -> LocalLlmStatus:
    """Start the local LLM (without waiting for it to load) or stop it; 409 while a step is running."""
    current = await local_llm_status(runs)
    if not current.is_switchable:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The assistant is always on here.")
    if current.state == LocalLlmState.PROCESSING:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_WHY_NOT[current.state])
    if is_on:
        await asyncio.to_thread(start, _LLM, wait=False)
    else:
        await asyncio.to_thread(stop, _LLM)
    return await local_llm_status(runs)


async def require_local_llm(runs: PostgresEnrichmentRunRepository) -> None:
    """409 with the reason when the local LLM can't answer now."""
    current = await local_llm_status(runs)
    if current.state != LocalLlmState.ON:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_WHY_NOT[current.state])
