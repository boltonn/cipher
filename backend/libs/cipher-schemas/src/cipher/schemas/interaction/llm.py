"""Chat-model provider configuration and the agent-config payload sent to the frontend."""

from typing import TypedDict

from pydantic import BaseModel, Field, field_validator

from cipher.schemas._base.base import BaseModel as CamelModel, StrEnum


class LLMProvider(StrEnum):
    """Model backends the chat agent can run against."""

    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GOOGLE = "google"
    LOCAL = "local"


# pyvllm's `llm` server (`analytics/pyvllm`, `pyvllm up llm`); the default
# `LLM__BASE_URL` when `LLM__PROVIDER=local`. Shared so the chat backend and the
# analytics prompt-runner resolve `local` identically.
LOCAL_LLM_BASE_URL = "http://localhost:8008/v1"
# LLM requests a step keeps in flight: the local server runs 16 at once (`--max-num-seqs`). Measured on 2,000
# Enron emails (signatures): 8 -> 9.8 emails/s, 16 -> 13.3, 32 -> 13.3.
DEFAULT_LLM_CONCURRENCY = 16
# How long an LLM server may go without answering any call (connection refused, rate limited, 502/503/504)
# before a step stops; shorter outages are waited out.
LLM_OUTAGE_SECONDS = 300.0


class LlmUnreachableError(ConnectionError):
    """The LLM server stopped answering. Steps stop and leave their files queued: the files didn't fail."""


# pyvllm's `translate` server (Gemma 4 E4B): pyprompt's `translate` pack, unless `PACK_LLMS__TRANSLATE__*` says otherwise.
LOCAL_TRANSLATE_BASE_URL = "http://localhost:8012/v1"
LOCAL_TRANSLATE_MODEL = "google/gemma-4-E4B-it"


class OpenAIClientKwargs(TypedDict, total=False):
    """What an `openai` SDK client is pointed with: unset keys fall back to the SDK's own env vars."""

    api_key: str
    base_url: str


class LLMSettings(BaseModel):
    """Server-side chat-model configuration, populated from ``LLM__*`` env vars.

    ``api_key`` falls back to the provider's own env var (``OPENAI_API_KEY``,
    ``GOOGLE_API_KEY``, ``ANTHROPIC_API_KEY``) when unset; ``local`` needs none.
    """

    provider: LLMProvider = Field(default=LLMProvider.OPENAI)
    model: str = Field(default="gpt-4o-mini")
    api_key: str | None = Field(default=None, description="Falls back to the provider's own env var if unset")
    base_url: str | None = Field(
        default=None, description="Override the provider base URL; required for a local server"
    )

    model_config = {"frozen": True}

    @field_validator("api_key", "base_url", mode="before")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        """Treat a blank ``.env`` value (``LLM__API_KEY=``) the same as an absent one.

        An empty string survives past a provider's own "is this set?" check and
        reaches the SDK client, which (Google in particular) treats an explicit
        empty ``base_url`` as an override that clobbers its computed default.
        """
        return value or None

    def openai_client_kwargs(self) -> OpenAIClientKwargs:
        """``api_key`` / ``base_url`` kwargs for an ``openai`` SDK client.

        ``local`` points at :data:`LOCAL_LLM_BASE_URL` and uses a throwaway key
        (vLLM ignores it); any other provider passes through only what is set and
        lets the SDK fall back to its own env var (``OPENAI_API_KEY``, ...).
        """
        if self.provider == LLMProvider.LOCAL:
            return {"api_key": self.api_key or "local", "base_url": self.base_url or LOCAL_LLM_BASE_URL}
        kwargs: OpenAIClientKwargs = {}
        if self.api_key:
            kwargs["api_key"] = self.api_key
        if self.base_url:
            kwargs["base_url"] = self.base_url
        return kwargs


class ModelOption(CamelModel):
    """One selectable model in the frontend's chat model picker."""

    id: str = Field(description="`provider:model` id the chat request echoes back")
    provider: LLMProvider
    label: str
    has_key: bool = Field(description="Whether the server can authenticate this model without a client-supplied key")


class AgentConfig(CamelModel):
    """What the chat UI needs to decide whether to prompt for an API key."""

    has_server_key: bool = Field(description="Whether the server can run its default model without a client key")
    models: list[ModelOption] = Field(description="Selectable models for the picker")
    default_model_id: str = Field(description="`provider:model` the server is configured for")


class LocalLlmState(StrEnum):
    """Whether the local LLM can answer, when it shares its GPU with the pipeline."""

    ON = "on"
    STARTING = "starting"
    OFF = "off"
    PROCESSING = "processing"


class LocalLlmStatus(CamelModel):
    """The local LLM's on/off switch. Without a shared GPU it isn't switchable and is assumed on."""

    is_switchable: bool = Field(description="The LLM shares the pipeline's GPU, so it is turned on and off by hand")
    state: LocalLlmState = Field(description="`processing`: off limits until the running steps finish")


class LocalLlmSwitch(CamelModel):
    """Turn the local LLM on or off."""

    is_on: bool
