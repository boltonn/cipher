"""pyprompt service settings.

The LLM connection reuses the same ``LLM__*`` env contract as the chat backend
(`cipher.schemas.interaction.llm.LLMSettings`): point ``LLM__BASE_URL`` at
OpenAI, a local vLLM server, or any OpenAI-compatible endpoint. Only the
`openai` SDK is used, so a non-OpenAI provider must speak that wire format.
"""

from pydantic import Field
from pydantic_settings import SettingsConfigDict

from cipher.schemas.interaction.llm import (
    LOCAL_TRANSLATE_BASE_URL,
    LOCAL_TRANSLATE_MODEL,
    LLMProvider,
    LLMSettings,
)
from cipher.utils.fastapi.settings import BaseServiceSettings


class Settings(BaseServiceSettings):
    """pyprompt service settings."""

    llm: LLMSettings = Field(
        default_factory=LLMSettings,
        description="Model + credentials, from LLM__PROVIDER / LLM__MODEL / LLM__API_KEY / LLM__BASE_URL",
    )
    pack_llms: dict[str, LLMSettings] = Field(
        default_factory=lambda: {
            "translate": LLMSettings(
                provider=LLMProvider.LOCAL, model=LOCAL_TRANSLATE_MODEL, base_url=LOCAL_TRANSLATE_BASE_URL
            )
        },
        description="Model per pack handle, for packs that don't run on `llm` (PACK_LLMS__TRANSLATE__MODEL ...); "
        "set every field of an overridden handle",
    )
    vllm_api_key: str | None = Field(
        default=None,
        alias="VLLM_API_KEY",
        description="Key pyvllm's servers require; used by local models that set no `api_key` of their own",
    )
    translation_retry_temperature: float = Field(
        default=0.3, ge=0, le=2, description="Sampling temperature of the one retry after a failed check"
    )
    temperature: float = Field(
        default=0.0, ge=0, le=2, description="Sampling temperature for extraction calls", alias="PROMPT_TEMPERATURE"
    )
    max_retries: int = Field(
        default=2,
        ge=0,
        le=5,
        description="Re-asks on a schema-validation failure, feeding the error back",
        alias="PROMPT_MAX_RETRIES",
    )
    request_timeout: float = Field(
        default=180.0, gt=0, description="Per-request timeout in seconds", alias="PROMPT_REQUEST_TIMEOUT"
    )
    client_retries: int = Field(
        default=0,
        ge=0,
        le=5,
        description="SDK retries on a timeout / connection error. 0: a timed-out generation would only repeat; "
        "the enrichment is FAILED and retried on the next run instead",
        alias="PROMPT_CLIENT_RETRIES",
    )
    max_identity_document_tokens: int = Field(
        default=600,
        gt=0,
        description="Output cap for the identity_document pack: every field of one document is ~150-250 tokens",
    )
    max_event_tokens: int = Field(
        default=4096,
        gt=0,
        description="Output cap for the events pack: room for a long itinerary (~230 tokens an event), still short "
        "enough that a model stuck repeating itself stops fast. Past it, the events finished so far are kept",
        alias="PROMPT_MAX_EVENT_TOKENS",
    )
    max_input_chars: int = Field(
        default=48_000,
        gt=0,
        description="Source text is truncated to this many characters before the prompt is built",
        alias="PROMPT_MAX_INPUT_CHARS",
    )

    model_config = SettingsConfigDict(env_file=".env", env_nested_delimiter="__", protected_namespaces=[])

    def llm_for(self, handle: str | None) -> LLMSettings:
        """The model a pack runs on: its own `pack_llms` entry, else the default `llm`."""
        return self.pack_llms.get(handle, self.llm) if handle else self.llm
