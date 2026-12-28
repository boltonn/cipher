"""Drive an OpenAI-compatible chat model for structured extraction.

`PromptRunner` is provider-agnostic through the `openai` SDK: set
`LLM__BASE_URL` to reach a local vLLM server or any compatible gateway. It
exposes the two registered tasks (`extract_entities`, `extract_events`) and a
generic `run` for a fully custom prompt.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from itertools import count
from typing import Any, Protocol, cast

from loguru import logger
from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI
from openai.types.chat import ChatCompletion, ChatCompletionContentPartParam, ChatCompletionMessageParam
from openai.types.shared_params import ResponseFormatJSONSchema
from pydantic import BaseModel, ValidationError
from pydantic_core import from_json

from cipher.schemas.content.translation import TranslationIssue
from cipher.schemas.graph.event import (
    DatePrecision,
    DeliveryDetails,
    EventStatus,
    EventType,
    LodgingDetails,
    ReservationDetails,
    TravelDetails,
)
from cipher.schemas.graph.ontology import default_ner_labels, default_relation_labels
from cipher.schemas.interaction.llm import LLM_OUTAGE_SECONDS, LLMProvider, LLMSettings, LlmUnreachableError
from pyprompt.errors import StructuredOutputError
from pyprompt.offsets import OffsetResolver, find_span
from pyprompt.prompts.registry import (
    COLUMNS,
    EMBLEM,
    ENTITIES,
    EVENTS,
    EXTRACT,
    IDENTITY_DOCUMENT,
    SIGNATURE,
    SUMMARIZE,
    TRANSLATE,
    TRAVEL_EVENTS,
    get_pack,
)
from pyprompt.schemas import (
    CombinedExtraction,
    EntityExtraction,
    EntitySpan,
    EventExtraction,
    LlmEmblems,
    LlmEvent,
    LlmEventOutput,
    LlmFileSummary,
    LlmIdentityDocument,
    LlmMembership,
    LlmSignatureOutput,
    LlmTableColumnsOutput,
    LlmTravelEventOutput,
    ParsedEvent,
    RelationSpan,
    build_combined_output_model,
    build_entity_output_model,
    build_table_columns_output_model,
)
from pyprompt.settings import Settings
from pyprompt.templating import render_custom
from pyprompt.translation import check, protect, strip_format_tags

# Gemma 4 image budget for documents (vLLM `max_soft_tokens`, one of 70/140/280/560/1120).
IMAGE_TOKENS = 1120
SUMMARY_IMAGE_TOKENS = 560


def _enum_or[T](default: T, value: str | None, enum_cls: type) -> T:
    """Coerce a model-supplied string to an enum member, falling back to `default`."""
    if not value:
        return default
    try:
        return enum_cls(value.strip().lower())
    except ValueError:
        return default


@dataclass(frozen=True, slots=True)
class TranslatedText:
    """One segment's translation and the checks it still fails."""

    text: str
    model: str
    issues: list[TranslationIssue] = field(default_factory=list)


_TRANSIENT_STATUS = {429, 502, 503, 504}
# per server: when calls started failing (since the last call that got through)
_down_since: dict[str, float] = {}


def _retry_after(exc: APIStatusError) -> float | None:
    value = exc.response.headers.get("retry-after")
    try:
        return float(value) if value else None
    except ValueError:
        return None


async def _complete(
    client: AsyncOpenAI, *, outage_seconds: float = LLM_OUTAGE_SECONDS, **request: Any
) -> ChatCompletion:
    """`chat.completions.create`, waiting out a server that is down, rate limiting or overloaded.

    A call that cannot connect, or gets 429/502/503/504, is sent again after a growing pause (`Retry-After`
    when the server gives one). Once the server has answered nothing for `outage_seconds`, raises
    `LlmUnreachableError` so a step stops instead of failing every file. Never resent after a timeout: the
    same generation would only time out again (see `client_retries`).
    """
    server = str(client.base_url)
    for attempt in count():
        try:
            completion = await client.chat.completions.create(**request)
            if _down_since.pop(server, None) is not None:
                logger.info(f"LLM server {server} answering again")
            return completion
        except APITimeoutError:
            raise
        except (APIConnectionError, APIStatusError) as exc:
            if isinstance(exc, APIStatusError) and exc.status_code not in _TRANSIENT_STATUS:
                raise
            if server not in _down_since:
                _down_since[server] = time.monotonic()
                logger.warning(f"LLM server {server} not answering ({exc}); waiting up to {outage_seconds:.0f} s")
            down_for = time.monotonic() - _down_since[server]
            if down_for >= outage_seconds:
                raise LlmUnreachableError(
                    f"LLM server {server} has not answered for {down_for:.0f} s ({exc}); local model: `pyvllm up llm`"
                ) from exc
            pause = min(30.0, 2.0**attempt)
            if isinstance(exc, APIStatusError):
                pause = _retry_after(exc) or pause
            await asyncio.sleep(min(pause, max(1.0, outage_seconds - down_for)))
    raise AssertionError("unreachable")


class PromptRunner:
    """A configured client plus the task methods that use it."""

    def __init__(self, settings: Settings):
        self._settings = settings
        llm = settings.llm
        self._model = llm.model
        self._pack_clients: dict[str, tuple[AsyncOpenAI, str]] = {}
        logger.info(
            f"✅ pyprompt runner ready (provider={llm.provider}, model={self._model}, "
            f"base_url={llm.openai_client_kwargs().get('base_url', 'default')})."
        )

    @cached_property
    def _client(self) -> AsyncOpenAI:
        """The default `llm`'s client, built on first use: a service can start without an LLM key."""
        return AsyncOpenAI(
            timeout=self._settings.request_timeout,
            max_retries=self._settings.client_retries,
            **self._settings.llm.openai_client_kwargs(),
        )

    # ---- registered tasks ------------------------------------------------- #
    async def extract_entities(
        self,
        text: str,
        *,
        labels: list[str] | None = None,
        relation_labels: list[str] | None = None,
        prompt: str | None = None,
        model: str | None = None,
    ) -> EntityExtraction:
        """Run the entities/relations pack and resolve offsets into `text`."""
        labels = labels or default_ner_labels()
        relation_labels = relation_labels or default_relation_labels()
        clipped = text[: self._settings.max_input_chars]

        template = get_pack(ENTITIES).load()
        system, user = template.render(text=clipped, labels=labels, relation_labels=relation_labels)
        if prompt:
            user = render_custom(prompt, clipped)

        # `label` fields are enum-locked to this exact vocabulary in the schema,
        # so the model cannot emit a paraphrase we'd have to guess at downstream.
        output_model = build_entity_output_model(tuple(labels), tuple(relation_labels))
        raw = await self._structured(system=system, user=user, model_cls=output_model, model=model)
        return _resolve_entity_spans(cast("_EntityOutput", raw), clipped)

    async def extract_events(
        self,
        text: str,
        *,
        reference_date: str | None = None,
        author: str | None = None,
        recipient: str | None = None,
        prompt: str | None = None,
        model: str | None = None,
        travel_only: bool = False,
    ) -> EventExtraction:
        """Run the events pack (or with `travel_only` the travel pack: trips and stays, no memberships).

        Enum-coerces each event's fields.
        """
        clipped = text[: self._settings.max_input_chars]

        pack = get_pack(TRAVEL_EVENTS if travel_only else EVENTS)
        system, user = pack.load().render(
            text=clipped, reference_date=reference_date, author=author, recipient=recipient
        )
        if prompt:
            user = render_custom(prompt, clipped)

        if travel_only:
            travel = await self._structured(
                system=system,
                user=user,
                model_cls=LlmTravelEventOutput,
                model=model,
                max_tokens=self._settings.max_event_tokens,
            )
            return EventExtraction(events=[_coerce_event(e) for e in travel.events], memberships=[])
        raw = await self._structured(
            system=system,
            user=user,
            model_cls=LlmEventOutput,
            model=model,
            max_tokens=self._settings.max_event_tokens,
        )
        return EventExtraction(
            events=[_coerce_event(e) for e in raw.events], memberships=_verbatim_memberships(raw.memberships, clipped)
        )

    async def extract_all(
        self,
        text: str,
        *,
        tasks: Collection[str] = ("entities", "events"),
        labels: list[str] | None = None,
        relation_labels: list[str] | None = None,
        reference_date: str | None = None,
        author: str | None = None,
        recipient: str | None = None,
        model: str | None = None,
    ) -> CombinedExtraction:
        """Run the combined `extract` pack -- entities/relations and/or events in one call.

        `tasks` selects which sections the prompt asks for; an unrequested section
        comes back empty. Offsets are resolved and event enums coerced exactly as
        the single-task methods do.
        """
        task_set = {t.strip().lower() for t in tasks}
        labels = labels or default_ner_labels()
        relation_labels = relation_labels or default_relation_labels()
        clipped = text[: self._settings.max_input_chars]

        template = get_pack(EXTRACT).load()
        system, user = template.render(
            text=clipped,
            tasks=sorted(task_set),
            labels=labels,
            relation_labels=relation_labels,
            reference_date=reference_date,
            author=author,
            recipient=recipient,
        )
        # Entity/relation `label` fields are enum-locked to the ontology vocabulary
        # (same as `extract_entities`); `events` stays permissive and is coerced.
        output_model = build_combined_output_model(tuple(labels), tuple(relation_labels))
        raw = cast(
            "_CombinedOutput", await self._structured(system=system, user=user, model_cls=output_model, model=model)
        )

        entities = _resolve_entity_spans(raw, clipped) if "entities" in task_set else EntityExtraction()
        events = (
            EventExtraction(
                events=[_coerce_event(e) for e in raw.events],
                memberships=_verbatim_memberships(raw.memberships, clipped),
            )
            if "events" in task_set
            else EventExtraction()
        )
        return CombinedExtraction(entities=entities, events=events)

    async def read_signature(
        self, block: str, *, sender: str | None = None, model: str | None = None
    ) -> LlmSignatureOutput:
        """Decide whether `block` (an email's last lines) ends in a signature and read it.

        Values the model did not copy verbatim from `block` are dropped.
        """
        template = get_pack(SIGNATURE).load()
        system, user = template.render(block=block, sender=sender or "unknown")
        raw = await self._structured(
            system=system,
            user=user,
            model_cls=LlmSignatureOutput,
            model=model,
            max_tokens=self._settings.max_event_tokens,
        )

        def verbatim(value: str | None) -> str | None:
            """The value as `block` writes it (inflected endings allowed), or None if it isn't there."""
            span = find_span(block, value)
            return block[slice(*span)] if span else None

        def keep(values: list[str]) -> list[str]:
            return [v for v in dict.fromkeys(verbatim(v) for v in values) if v]

        if not raw.is_signature:
            return LlmSignatureOutput()
        return LlmSignatureOutput(
            is_signature=True,
            signature=verbatim(raw.signature),
            person_name=verbatim(raw.person_name),
            organizations=keep(raw.organizations),
            role=verbatim(raw.role),
            phones=keep(raw.phones),
            emails=keep(raw.emails),
            websites=keep(raw.websites),
            addresses=keep(raw.addresses),
        )

    async def read_identity_document(
        self,
        image_url: str,
        *,
        ocr_text: str | None = None,
        mrz_fields: dict[str, str] | None = None,
        model: str | None = None,
    ) -> LlmIdentityDocument:
        """Read one identity document from an image (a `data:` or http URL).

        `ocr_text` is the page's OCR text; `mrz_fields` are values whose MRZ check digits passed.

        A local Gemma 4 gets its largest image budget (1120 tokens, vs 280 by default): small print on a
        card is unreadable at the default.
        """
        pack = get_pack(IDENTITY_DOCUMENT)
        mrz_lines = "\n".join(f"{name}: {value}" for name, value in (mrz_fields or {}).items())
        system, user = pack.load().render(ocr_text=ocr_text or "", mrz_fields=mrz_lines)
        is_local = self._settings.llm_for(pack.llm).provider == LLMProvider.LOCAL
        try:
            return await self._structured(
                system=system,
                user=user,
                model_cls=LlmIdentityDocument,
                model=model,
                max_tokens=self._settings.max_identity_document_tokens,
                image_url=image_url,
                extra_body={"mm_processor_kwargs": {"max_soft_tokens": IMAGE_TOKENS}} if is_local else None,
            )
        except StructuredOutputError as error:
            # Guided decoding: after `"is_identity_document": false` the model wants to stop, but every field
            # is required, so it pads with whitespace to the cap. Its answer is the first field.
            if (error.partial or {}).get("is_identity_document") is False:
                return LlmIdentityDocument.not_a_document()
            raise

    async def find_emblems(self, image_url: str, *, fine_detail: bool = False, model: str | None = None) -> LlmEmblems:
        """The logos, crests and seals in an image (a `data:` or http URL): boxes, text and what they identify.

        `fine_detail` gives a local Gemma 4 its largest image budget (as for identity documents), for small marks
        on a page or in a photo; a logo file reads fine, and three times faster, at the default.
        """
        pack = get_pack(EMBLEM)
        system, user = pack.load().render()
        is_local = self._settings.llm_for(pack.llm).provider == LLMProvider.LOCAL
        return await self._structured(
            system=system,
            user=user,
            model_cls=LlmEmblems,
            model=model,
            max_tokens=1024,
            image_url=image_url,
            extra_body={"mm_processor_kwargs": {"max_soft_tokens": IMAGE_TOKENS}} if is_local and fine_detail else None,
        )

    @property
    def model_name(self) -> str:
        """The configured model id (what a stored result records as its model)."""
        return self._model

    async def summarize(
        self,
        content: str,
        *,
        title: str,
        filetype: str,
        image_url: str | None = None,
        language: str = "English",
        model: str | None = None,
    ) -> LlmFileSummary:
        """A 2-4 sentence summary of one file: its text, a table preview, or an image (`image_url`) with any OCR text.

        A local Gemma 4 sees an image at a mid budget (560 tokens, vs 280 by default), enough for signs and screens.
        """
        limit = self._settings.max_input_chars
        clipped = content if len(content) <= limit else content[:limit] + "\n[... truncated]"
        pack = get_pack(SUMMARIZE)
        system, user = pack.load().render(
            content=clipped, title=title, filetype=filetype, language=language, has_image=image_url is not None
        )
        is_local = self._settings.llm_for(pack.llm).provider == LLMProvider.LOCAL
        return await self._structured(
            system=system,
            user=user,
            model_cls=LlmFileSummary,
            model=model,
            max_tokens=self._settings.max_event_tokens,
            image_url=image_url,
            extra_body={"mm_processor_kwargs": {"max_soft_tokens": SUMMARY_IMAGE_TOKENS}}
            if image_url and is_local
            else None,
        )

    def _client_for(self, handle: str | None) -> tuple[AsyncOpenAI, str]:
        """The client and model id a pack runs on: its own `pack_llms` entry, else the default `llm`."""
        if handle is None or handle not in self._settings.pack_llms:
            return self._client, self._model
        if handle not in self._pack_clients:
            llm = self._settings.pack_llms[handle]
            if llm.provider == LLMProvider.LOCAL and not llm.api_key and self._settings.vllm_api_key:
                llm = llm.model_copy(update={"api_key": self._settings.vllm_api_key})
            client = AsyncOpenAI(
                timeout=self._settings.request_timeout,
                max_retries=self._settings.client_retries,
                **llm.openai_client_kwargs(),
            )
            self._pack_clients[handle] = (client, llm.model)
        return self._pack_clients[handle]

    def pack_model_name(self, task: str) -> str:
        """The model id a registered pack runs on (what a stored result records as its model)."""
        return self._client_for(get_pack(task).llm)[1]

    def pack_llm(self, task: str) -> LLMSettings:
        """The model settings a registered pack runs on."""
        return self._settings.llm_for(get_pack(task).llm)

    async def translate(
        self,
        text: str,
        *,
        source_language: str | None = None,
        target_language: str = "English",
        protected_spans: list[tuple[int, int]] | None = None,
    ) -> TranslatedText:
        """Translate one segment, keeping its layout, `<sN>` formatting tags and protected spans.

        Args:
            text: The segment (a paragraph, list, table or label), at most a few thousand characters.
            source_language: Language name of `text` when known ("Russian"); the model infers it otherwise.
            target_language: Language name to translate into.
            protected_spans: (start, end) spans of `text` copied through unchanged (URLs, addresses, codes).

        Returns:
            The translation and any check it still fails after one retry at a higher temperature. A
            segment whose tags did not survive comes back without them.
        """
        pack = get_pack(TRANSLATE)
        client, model = self._client_for(pack.llm)
        # vLLM's switch for Gemma thinking; a hosted OpenAI-style API may reject unknown fields.
        is_local = self._settings.llm_for(pack.llm).provider == LLMProvider.LOCAL
        extra_body = {"chat_template_kwargs": {"enable_thinking": False}} if is_local else None
        source = protect(text, protected_spans or [])
        system, user = pack.load().render(
            text=source.text, source_language=source_language, target_language=target_language
        )
        best: tuple[str, list[TranslationIssue]] | None = None
        for temperature in (self._settings.temperature, self._settings.translation_retry_temperature):
            completion = await _complete(
                client,
                model=model,
                messages=_messages(system, user),
                temperature=temperature,
                max_tokens=256 + len(source.text),
                extra_body=extra_body,
            )
            output = (completion.choices[0].message.content or "").strip()
            issues = check(source, output)
            if best is None or len(issues) < len(best[1]):
                best = (output, issues)
            if not issues:
                break
        output, issues = best
        if TranslationIssue.FORMATTING_LOST in issues:
            output = strip_format_tags(output)
        return TranslatedText(text=source.restore(output), model=model, issues=issues)

    async def aclose(self) -> None:
        """Close the HTTP clients: at a service's shutdown, or when each call runs in its own event loop."""
        if "_client" in self.__dict__:
            await self._client.close()
        for client, _ in self._pack_clients.values():
            await client.close()

    async def type_table_columns(
        self,
        table: str,
        *,
        field_types: dict[str, str],
        verbs: dict[str, str],
        model: str | None = None,
    ) -> LlmTableColumnsOutput:
        """Type a table preview's columns onto `field_types` (id -> description), with roles and row relationships."""
        template = get_pack(COLUMNS).load()
        system, user = template.render(
            table=table[: self._settings.max_input_chars], field_types=field_types, verbs=verbs
        )
        strict = build_table_columns_output_model(tuple(field_types), tuple(verbs))
        raw = await self._structured(system=system, user=user, model_cls=strict, model=model)
        return LlmTableColumnsOutput.model_validate(raw.model_dump())

    async def run(
        self,
        *,
        prompt: str,
        text: str | None = None,
        system: str | None = None,
        json_schema: dict | None = None,
        model: str | None = None,
    ) -> dict:
        """Run a fully custom prompt. With `json_schema`, returns the parsed object; else `{'text': ...}`."""
        user = render_custom(prompt, text)
        messages = _messages(system, user)

        if json_schema is None:
            completion = await _complete(
                self._client,
                model=model or self._model,
                messages=messages,
                temperature=self._settings.temperature,
            )
            return {"text": completion.choices[0].message.content or ""}

        response_format = _json_schema_format("custom", json_schema)
        completion = await _complete(
            self._client,
            model=model or self._model,
            messages=messages,
            temperature=self._settings.temperature,
            response_format=response_format,
        )
        content = completion.choices[0].message.content or "{}"
        try:
            return json.loads(content)
        except json.JSONDecodeError as exc:
            raise StructuredOutputError(f"Custom prompt did not return valid JSON: {exc}") from exc

    # ---- internals ------------------------------------------------------- #
    async def _structured[M: BaseModel](
        self,
        *,
        system: str,
        user: str,
        model_cls: type[M],
        model: str | None,
        max_tokens: int | None = None,
        image_url: str | None = None,
        extra_body: dict | None = None,
    ) -> M:
        """Call the model with `model_cls`'s JSON Schema as the response format, retrying on a schema miss.

        The schema is sent non-strict: strict mode makes every optional field
        required, and a guided-decoding server (vLLM) then lets a model that
        wants to stop pad with whitespace until it times out. Output cut off at
        `max_tokens` keeps every item the model finished (`_complete_prefix`)
        rather than failing -- asking again at temperature 0 would only cut off
        at the same place.
        """
        messages = _messages(system, user, image_url=image_url)
        response_format = _json_schema_format(model_cls.__name__, model_cls.model_json_schema())
        last_error = ""
        for attempt in range(self._settings.max_retries + 1):
            completion = await _complete(
                self._client,
                model=model or self._model,
                messages=messages,
                temperature=self._settings.temperature,
                response_format=response_format,
                max_tokens=max_tokens,
                extra_body=extra_body,
            )
            choice = completion.choices[0]
            if choice.finish_reason == "length":
                logger.warning(f"Output hit the {max_tokens}-token cap; keeping the items finished before it")
                return _complete_prefix(model_cls, choice.message.content or "")
            if choice.message.refusal:
                last_error = f"model refused: {choice.message.refusal}"
            else:
                try:
                    return model_cls.model_validate_json(choice.message.content or "")
                except ValidationError as exc:
                    last_error = str(exc)

            logger.warning(f"pyprompt structured attempt {attempt + 1} failed: {last_error}")
            messages = [
                *messages,
                {
                    "role": "user",
                    "content": f"That response was invalid ({last_error}). Reply again as valid JSON only.",
                },
            ]

        raise StructuredOutputError(
            f"No schema-valid response after {self._settings.max_retries + 1} attempts: {last_error}"
        )


def _complete_prefix[M: BaseModel](model_cls: type[M], content: str) -> M:
    """Validate JSON cut off mid-generation, keeping only what the model finished writing.

    Generation is sequential, so only the last-opened value is unfinished: the last list item
    (a whole event, entity...) or the last scalar is dropped rather than kept half-written.
    """

    def drop_unfinished(node: dict | list) -> None:
        if isinstance(node, list):
            if node:
                node.pop()
            return
        if not node:
            return
        last_key = next(reversed(node))
        if isinstance(node[last_key], dict | list):
            drop_unfinished(node[last_key])
        else:
            node.pop(last_key)

    try:
        try:
            data = from_json(content)
        except ValueError:
            data = from_json(content, allow_partial=True)
            if isinstance(data, dict):
                drop_unfinished(data)
        return model_cls.model_validate(data)
    except (ValueError, ValidationError) as exc:
        try:
            partial = from_json(content, allow_partial=True)
        except ValueError:
            partial = None
        raise StructuredOutputError(
            f"Output hit the token cap and the finished part is unusable: {exc}",
            partial=partial if isinstance(partial, dict) else None,
        ) from exc


def _verbatim_memberships(memberships: list[LlmMembership], source: str) -> list[LlmMembership]:
    """Keep memberships whose organization occurs in `source`, written as the source writes it.

    An address that can't be found is dropped. Inflected forms count (`find_span`).
    """
    kept: dict[str, LlmMembership] = {}
    for membership in memberships:
        org_span = find_span(source, membership.organization)
        if org_span is None:
            continue
        address_span = find_span(source, membership.address)
        organization = source[slice(*org_span)]
        kept.setdefault(
            organization.casefold(),
            LlmMembership(organization=organization, address=source[slice(*address_span)] if address_span else None),
        )
    return list(kept.values())


def _messages(system: str | None, user: str, *, image_url: str | None = None) -> list[ChatCompletionMessageParam]:
    messages: list[ChatCompletionMessageParam] = []
    if system:
        messages.append({"role": "system", "content": system})
    if image_url:
        content: list[ChatCompletionContentPartParam] = [
            {"type": "image_url", "image_url": {"url": image_url}},
            {"type": "text", "text": user},
        ]
        messages.append({"role": "user", "content": content})
    else:
        messages.append({"role": "user", "content": user})
    return messages


def _json_schema_format(name: str, schema: dict) -> ResponseFormatJSONSchema:
    """A non-strict JSON Schema response format (strict mode makes every optional field required)."""
    return {"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": False}}


class _EntityItem(Protocol):
    @property
    def surface_text(self) -> str: ...
    @property
    def label(self) -> str: ...


class _RelationItem(Protocol):
    @property
    def label(self) -> str: ...
    @property
    def head_text(self) -> str: ...
    @property
    def tail_text(self) -> str: ...


class _EntityOutput(Protocol):
    """`LlmEntityOutput` or its enum-locked variant (`build_entity_output_model`): built at run time."""

    @property
    def entities(self) -> Sequence[_EntityItem]: ...
    @property
    def relations(self) -> Sequence[_RelationItem]: ...


class _CombinedOutput(_EntityOutput, Protocol):
    """The combined `extract` pack's output model (`build_combined_output_model`)."""

    @property
    def events(self) -> Sequence[LlmEvent]: ...
    @property
    def memberships(self) -> list[LlmMembership]: ...


def _resolve_entity_spans(raw: _EntityOutput, source: str) -> EntityExtraction:
    """Turn offset-free model output into `EntitySpan` / `RelationSpan` grounded in `source`.

    Accepts either `LlmEntityOutput` or the enum-locked variant from
    `build_entity_output_model` -- both expose the same `entities` / `relations`
    fields with `surface_text` / `label` / `head_text` / `tail_text`.
    """
    resolver = OffsetResolver(source)
    spans: list[EntitySpan] = []
    surface_to_starts: dict[str, list[int]] = {}
    for item in raw.entities:
        located = resolver.locate(item.surface_text)
        if located is None:
            continue
        start, end = located
        spans.append(
            EntitySpan(
                surface_text=item.surface_text,
                label=item.label.strip().lower(),
                start_offset=start,
                end_offset=end,
            )
        )
        surface_to_starts.setdefault(item.surface_text.strip(), []).append(start)

    relations: list[RelationSpan] = []
    for rel in raw.relations:
        pair = _closest_pair(
            surface_to_starts.get(rel.head_text.strip(), []),
            surface_to_starts.get(rel.tail_text.strip(), []),
        )
        if pair is None:
            continue
        head_start, tail_start = pair
        relations.append(
            RelationSpan(
                label=rel.label.strip().lower(),
                head_text=rel.head_text,
                tail_text=rel.tail_text,
                head_start=head_start,
                tail_start=tail_start,
            )
        )
    return EntityExtraction(entities=spans, relations=relations)


def _closest_pair(heads: list[int], tails: list[int]) -> tuple[int, int] | None:
    """The (head_start, tail_start) with the smallest gap.

    Binds a relation to the nearest occurrences when a surface form appears more
    than once. None if either side never resolved.
    """
    if not heads or not tails:
        return None
    pairs = [(h, t) for h in heads for t in tails if h != t]
    return min(pairs, key=lambda pair: abs(pair[0] - pair[1])) if pairs else None


_DETAIL_FIELDS: dict[EventType, tuple[type, tuple[str, ...]]] = {
    EventType.TRAVEL: (TravelDetails, ("operator", "number", "confirmation")),
    EventType.LODGING: (LodgingDetails, ("operator", "confirmation", "nights", "guests")),
    EventType.RESERVATION: (ReservationDetails, ("operator", "confirmation", "party_size")),
    EventType.DELIVERY: (DeliveryDetails, ("carrier", "tracking_number", "order_number")),
}


def _build_details(event_type: EventType, event) -> BaseModel | None:
    """Assemble the typed `details` member for `event_type` from the flat `LlmEvent` fields.

    Returns None when the type carries no detail row or the model supplied nothing
    usable for it (a bad value -- e.g. a non-ISO currency -- drops the whole blob).
    """
    spec = _DETAIL_FIELDS.get(event_type)
    if spec is None:
        return None
    model_cls, fields = spec
    values = {name: getattr(event, name, None) for name in fields}
    if not any(v is not None for v in values.values()):
        return None
    try:
        return model_cls(**values)
    except ValidationError:
        return None


def _coerce_event(event) -> ParsedEvent:
    """Map one `LlmEvent` to a `ParsedEvent` with enum fields and a typed `details` blob."""
    event_type = _enum_or(EventType.OTHER, event.event_type, EventType)
    return ParsedEvent(
        title=event.title,
        summary=event.summary,
        event_type=event_type,
        date_start=event.date_start,
        date_end=event.date_end,
        timezone=event.timezone,
        is_all_day=event.is_all_day,
        date_precision=_enum_or(DatePrecision.DAY, event.date_precision, DatePrecision),
        status=_enum_or(EventStatus.CONFIRMED, event.status, EventStatus),
        confidence=_clamp01(event.confidence),
        details=_build_details(event_type, event),
        participants=event.participants,
        places=event.places,
    )


def _clamp01(value: float | None) -> float | None:
    """Keep a model-supplied confidence inside [0, 1]; None stays None."""
    if value is None:
        return None
    return max(0.0, min(1.0, value))
