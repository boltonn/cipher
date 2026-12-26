from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends
from loguru import logger

from pyprompt.runner import PromptRunner
from pyprompt.settings import Settings

settings = Settings()


async def prompt_runner() -> AsyncGenerator[PromptRunner]:
    """Lifespan dependency: one `PromptRunner`, so every request shares its LLM connections; closed at shutdown."""
    runner = PromptRunner(settings)
    yield runner
    await runner.aclose()
    logger.info("🛑 App shutdown. Closed the LLM connections.")


PromptRunnerDep = Annotated[PromptRunner, Depends(prompt_runner, scope="lifespan")]
