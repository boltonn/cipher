"""The task registry: task name -> (prompt pack, structured-output model).

Prompt packs are shipped inside the wheel (`pyproject.toml` force-include), so
`files(...)` resolves them both from source and from an installed package.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from pydantic import BaseModel

from pyprompt.errors import PromptPackNotFoundError
from pyprompt.schemas import (
    LlmCombinedOutput,
    LlmEmblems,
    LlmEntityOutput,
    LlmEventOutput,
    LlmFileSummary,
    LlmIdentityDocument,
    LlmSignatureOutput,
    LlmTableColumnsOutput,
    LlmTravelEventOutput,
)
from pyprompt.templating import PromptTemplate, load_prompt

COLUMNS = "columns"
ENTITIES = "entities"
EVENTS = "events"
EMBLEM = "emblem"
EXTRACT = "extract"
IDENTITY_DOCUMENT = "identity_document"
SIGNATURE = "signature"
SUMMARIZE = "summarize"
TRANSLATE = "translate"
TRAVEL_EVENTS = "travel_events"


@dataclass(frozen=True, slots=True)
class PromptPack:
    """One registered extraction task."""

    task: str
    relative_path: str
    output_model: type[BaseModel] | None
    llm: str | None = None
    """Handle in `Settings.pack_llms` of the model this pack runs on; None: the default `llm`."""

    def load(self) -> PromptTemplate:
        """Load the pack's template from package resources."""
        resource = files("pyprompt.prompts").joinpath(self.relative_path)
        return load_prompt(Path(str(resource)))


REGISTRY: dict[str, PromptPack] = {
    COLUMNS: PromptPack(task=COLUMNS, relative_path="columns/v1.md", output_model=LlmTableColumnsOutput),
    ENTITIES: PromptPack(task=ENTITIES, relative_path="entities/v1.md", output_model=LlmEntityOutput),
    EVENTS: PromptPack(task=EVENTS, relative_path="events/v1.md", output_model=LlmEventOutput),
    EMBLEM: PromptPack(task=EMBLEM, relative_path="emblem/v1.md", output_model=LlmEmblems),
    EXTRACT: PromptPack(task=EXTRACT, relative_path="extract/v1.md", output_model=LlmCombinedOutput),
    IDENTITY_DOCUMENT: PromptPack(
        task=IDENTITY_DOCUMENT, relative_path="identity_document/v1.md", output_model=LlmIdentityDocument
    ),
    SIGNATURE: PromptPack(task=SIGNATURE, relative_path="signature/v1.md", output_model=LlmSignatureOutput),
    SUMMARIZE: PromptPack(task=SUMMARIZE, relative_path="summarize/v1.md", output_model=LlmFileSummary),
    TRAVEL_EVENTS: PromptPack(
        task=TRAVEL_EVENTS, relative_path="travel_events/v1.md", output_model=LlmTravelEventOutput
    ),
    TRANSLATE: PromptPack(task=TRANSLATE, relative_path="translate/v1.md", output_model=None, llm="translate"),
}


def get_pack(task: str) -> PromptPack:
    """Look up a registered task, raising `PromptPackNotFoundError` if unknown."""
    try:
        return REGISTRY[task]
    except KeyError as exc:
        raise PromptPackNotFoundError(f"Unknown task '{task}'. Known: {sorted(REGISTRY)}") from exc
