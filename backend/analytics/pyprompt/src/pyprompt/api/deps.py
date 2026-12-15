from typing import Annotated

from fastapi import Depends
from loguru import logger

from pyprompt.runner import PromptRunner
from pyprompt.settings import Settings

settings = Settings()


async def prompt_runner() -> PromptRunner:
    """Lifespan dependency: the shared `PromptRunner` (a stateless HTTP client), built once at startup."""
    runner = PromptRunner(settings)
    logger.info("✅ pyprompt ready.")
    return runner


PromptRunnerDep = Annotated[PromptRunner, Depends(prompt_runner, scope="lifespan")]
