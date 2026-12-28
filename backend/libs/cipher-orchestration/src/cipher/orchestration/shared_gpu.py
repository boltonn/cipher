"""One GPU for both the pipeline's models and the local LLM (`LLM_SHARES_GPU`): one of them holds it at a time."""

from cipher.schemas.interaction.llm import LLMProvider


def make_room(*, for_llm: bool) -> None:
    """Start pyvllm's `llm` for a step that calls it, or stop it so a GPU step has the memory.

    `cipher worker` calls this in the step's own process, so a slow model start neither blocks the worker nor
    escapes the step's log. A hosted LLM is never started.
    """
    from pyprompt import Settings  # noqa: PLC0415
    from pyvllm.models import MODELS
    from pyvllm.server import start, stop

    if not for_llm:
        stop(MODELS["llm"])
    elif Settings().llm.provider == LLMProvider.LOCAL:
        start(MODELS["llm"])
