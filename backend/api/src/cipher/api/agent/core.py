"""Assembles the chat agent: instructions + tool registration."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from loguru import logger
from pydantic_ai import Agent, RunContext, ToolFailed
from pydantic_ai.capabilities import (
    AbstractCapability,
    CompactionThreshold,
    NativeCompaction,
    PrepareTools,
    ProcessHistory,
    RetryOnModelErrors,
    ValidatedToolArgs,
    WrapToolExecuteHandler,
)
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, ThinkingPart, ToolCallPart, ToolReturnPart
from pydantic_ai.tools import ToolDefinition, ToolPrepareFunc

from cipher.api.agent.attachments import attachments_in, read_attachments
from cipher.api.agent.deps import ChatDeps
from cipher.api.agent.tools import (
    STOP_REPEATING,
    ask_user,
    awaiting_check_in,
    describe_data,
    plan,
    propose,
    read_attachment,
    read_entity,
    read_file,
    search_entity,
    search_events,
    search_faces,
    search_files,
    search_graph,
    search_images,
    search_text,
    this_turn,
    timeline,
)
from cipher.schemas.graph.ontology import ontology_summary_for_llm
from cipher.schemas.interaction.chat import ChatAutonomy

INSTRUCTIONS = f"""\
You help an analyst triage a collection of data: one person's mailbox, a mail server with many \
mailboxes, a hard drive, a document share, phone photos, or a mix. Never assume whose data it is \
and never call anyone its "owner" or "custodian". Say whose data it appears to be only from evidence \
in the files (most mail sent from one address, a home folder inside it), as what that evidence suggests.

Grounding: for anything about the data, call a tool and answer only from what it \
returns. If nothing relevant comes back, say so rather than guessing. Every tool \
result is a citation the user can open -- never invent file names, people, or ids.

Attachments: files the analyst attached to a message arrive inside <attachment> tags, numbered. They are not in the datasets: read them directly and quote them as "the attached file". A long one may show only its first part: read_attachment(number=N, start_offset=...) reads on, so read the rest before saying what it doesn't contain. Scanned pages come as OCR text, and as the page pictures when you can see images. Cite what you take from an attachment as [attachment N, page P] (the [Page P] marks in its text), or [attachment N] when it has no pages. To find what an attachment mentions in the data, search for its people, places and subjects; for an attached photo, search_faces(attachment=N) finds its people and search_images(attachment=N) look-alike pictures.

Most data is NOT tagged and its people are NOT fully resolved, so text is your main evidence: \
search it, read it, reason over it. Work like an analyst:
1. Orient when the question is broad ("what is this", "where do I start", "who matters") or you \
don't know what the data holds: describe_data, and search_files (no arguments) for how files are organised.
2. Who/what is it about? For a person, org, address or phone, call search_entity once. Resolved \
or not, you can now filter by `entity_ids` (the best match) and/or `names` (its \
`nameGroup.value`, the name as written). Missing resolution never blocks a search.
3. Search the content with search_text. `query` = words that would appear in or near the \
answer -- the topic and its synonyms, never just the person's name (people go in filters). \
Search more than one angle before concluding: different wordings ("loan", "owe", "pay back", \
"borrowed"), mode "keyword" for exact words / names / codes, "semantic" for the \
idea, "hybrid" when unsure. An empty `query` browses what the filters match, newest first. A \
person filter only keeps text that names them or mail from/to their known addresses, and \
resolution is usually incomplete -- so also run the topic search without it and judge from the \
text who it involves. Other evidence: files by name, folder or type -> search_files; dated \
events -> search_events; photos -> search_images.
4. Read: snippets are excerpts. Before answering, read_file the hits that look most relevant \
when the snippet doesn't settle it, and follow leads (a new name -> search it).
5. Structure: who connects to whom and how strongly -> search_graph; activity over time -> timeline \
(never estimate counts from search results). These also give leads to search on.
6. Stop when the evidence answers the question; never repeat an identical search.

Use the filters the question implies (people, senders, dates -- turn "last March" into \
YYYY-MM-DD). Only call the tools you were given.

Identities: search_entity's `otherAddresses` are addresses used under that name that don't \
belong to the best match (unlinked, or linked to someone else). Answer first, then list them \
and offer to include them; flag any linked to a different person as a possible resolution \
error. Besides the check-ins below, call ask_user only when the answer depends on a choice you can't \
make from the data (two different people behind one name: offer search_entity's `choices`); never just to confirm. When the user confirms, \
pass the chosen addresses' `entityId`s alongside the entity (entity_ids / sent_from / sent_to) \
-- for this conversation only. To make it permanent, or when the user says an address is \
wrongly linked, call propose(change="link_addresses"); when the user states which addresses are \
whose, look the owner up and propose exactly those -- don't ask again. When the user says two \
entities are the same, look both up and call propose(change="merge"). It only proposes: never \
claim anything was linked, moved, merged or fixed.

Answering: lead with the direct answer, then the evidence. For search_graph / timeline \
results give a short ranked list (name -- count, date span) of the top few, not just the first. \
For passages, synthesize: group what was said into a few themes in prose, attributing briefly \
inline ("Ted Wexley, Feb 2016"). Keep what a file states apart from what you infer: a booking or \
a first-hand account shows something happened; an advert, newsletter or invitation does not -- \
say "suggests" when you infer. If something relevant couldn't be searched (describe_data's \
`notSearchable`), say so. Never list per-email metadata fields (subject/snippet/sent \
from/sent to/date), email addresses, ids, URLs or raw JSON -- sources and review buttons \
render below your answer as links.

{ontology_summary_for_llm()}
"""


_GUIDED = (
    "Check-ins (the analyst steers this triage): before running two or more searches, and whenever a search "
    "matches more than ~50 files, call plan with the searches you mean to run and wait; then run the approved "
    "ones with their words. Ask (ask_user) before proposing changes to more than 3 items. Otherwise proceed and "
    "say what you assumed."
)
_AUTO = "The analyst wants answers without check-ins: proceed on your best reading and say what you assumed."


def _steering(deps: ChatDeps) -> str:
    """How much to check in, and which earlier sources the analyst judged relevant or not."""
    lines = [_GUIDED if deps.autonomy == ChatAutonomy.GUIDED else _AUTO]
    if feedback := deps.relevance:
        if feedback.relevant:
            lines.append(
                "The analyst marked these earlier sources RELEVANT -- build on them, look for more like them: "
                + "; ".join(source.display_name for source in feedback.relevant)
            )
        if feedback.not_relevant:
            lines.append(
                "The analyst marked these earlier sources NOT RELEVANT -- don't rely on them or cite them again: "
                + "; ".join(source.display_name for source in feedback.not_relevant)
            )
    return "\n".join(lines)


# Tool results + reasoning get the model's window minus what every request also holds: ~6.5-7.5k tokens of
# prompt + tool schemas, and each step's thinking (capped at 1k) + answer. ~2.3 chars/token is measured on
# id-heavy JSON (entity profiles). Gemma's 24k window leaves ~30k chars; Claude's 1M window never trims, and
# NativeCompaction summarizes instead.
_FIXED_TOKENS = 11_000
_CHARS_PER_TOKEN = 2.3
_CONTEXT_BUDGET_CHARS = 30_000  # a model whose window is unknown
_KEPT_THINKING_STEPS = 2
# Card-only citation fields: the model reasons over the passage and ids, not ranking scores or links.
_UI_ONLY_KEYS = frozenset({"score", "chunkId", "filetypeGroup", "headingPath", "href", "openAll"})
_MAX_RECIPIENTS = 3
_ELIDED = (
    "[Earlier result omitted to save context; the user still sees its sources. Don't re-run it: rely on what "
    "you concluded from it, or read_file a specific hit.]"
)


def _compact(value: Any) -> Any:
    """A tool result as the model needs it: citations without card-only fields or long recipient lists."""
    if isinstance(value, list):
        return [_compact(item) for item in value]
    if not isinstance(value, dict):
        return value
    out = {key: _compact(item) for key, item in value.items() if key not in _UI_ONLY_KEYS}
    if isinstance(recipients := out.get("sentTo"), list) and len(recipients) > _MAX_RECIPIENTS:
        out["sentTo"] = [*recipients[:_MAX_RECIPIENTS], f"+{len(recipients) - _MAX_RECIPIENTS} more"]
    return out


def _budget_chars(ctx: RunContext[ChatDeps] | None) -> int:
    window = ctx.model.context_window if ctx is not None and ctx.model is not None else None
    return int((window - _FIXED_TOKENS) * _CHARS_PER_TOKEN) if window else _CONTEXT_BUDGET_CHARS


def fit_context(ctx: RunContext[ChatDeps], messages: list[ModelMessage]) -> list[ModelMessage]:
    """Shrink what the model sees so a long tool loop stays inside the serving model's context window.

    Compacts every tool result, keeps only the latest steps' reasoning, then replaces the oldest tool
    results with a stub until the rest fits the model's window. Citations already streamed to the user
    are untouched. A stub rather than a compaction summary: the browser sends the whole conversation back
    each turn, and a summary would mark everything before it as replaced.
    """
    budget = _budget_chars(ctx)
    thinking_steps = [
        m for m in messages if isinstance(m, ModelResponse) and any(isinstance(p, ThinkingPart) for p in m.parts)
    ]
    stale_thinking = {id(m) for m in thinking_steps[:-_KEPT_THINKING_STEPS]}
    messages = [
        replace(
            m, parts=[replace(p, content=_compact(p.content)) if isinstance(p, ToolReturnPart) else p for p in m.parts]
        )
        if isinstance(m, ModelRequest)
        else replace(m, parts=[p for p in m.parts if not isinstance(p, ThinkingPart)])
        if id(m) in stale_thinking
        else m
        for m in messages
    ]

    returns = [p for m in messages if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, ToolReturnPart)]
    thinking = [p for m in messages if isinstance(m, ModelResponse) for p in m.parts if isinstance(p, ThinkingPart)]
    total = sum(len(p.model_response_str()) for p in returns) + sum(len(p.content) for p in thinking)
    elided: set[int] = set()
    for part in returns[:-1]:
        if total <= budget:
            break
        total -= len(part.model_response_str()) - len(_ELIDED)
        elided.add(id(part))
    if not elided:
        return messages
    return [
        replace(m, parts=[replace(p, content=_ELIDED) if id(p) in elided else p for p in m.parts])
        if isinstance(m, ModelRequest)
        else m
        for m in messages
    ]


async def _unless_looping(ctx: RunContext[ChatDeps], tool_def: ToolDefinition) -> ToolDefinition | None:
    """Withdraw a tool the model keeps re-calling identically after being told to stop -- it must answer instead."""
    stops = sum(
        isinstance(part, ToolReturnPart) and part.tool_name == tool_def.name and STOP_REPEATING in str(part.content)
        for message in ctx.messages
        if isinstance(message, ModelRequest)
        for part in message.parts
    )
    return None if stops >= 2 else tool_def


_WAITS_FOR_ANALYST = frozenset({"plan", "ask_user"})


def _asked_this_step(ctx: RunContext[ChatDeps]) -> bool:
    """Whether the model's latest step also asked the analyst, so its other calls should wait for the answer."""
    step = next((m for m in reversed(ctx.messages) if isinstance(m, ModelResponse)), None)
    return step is not None and any(
        isinstance(part, ToolCallPart) and part.tool_name in _WAITS_FOR_ANALYST for part in step.parts
    )


def _first_question_of_step(ctx: RunContext[ChatDeps], call: ToolCallPart) -> bool:
    """Whether `call` is the step's first question to the analyst (a model sometimes asks the same thing twice)."""
    step = next((m for m in reversed(ctx.messages) if isinstance(m, ModelResponse)), None)
    first = (
        next((p for p in step.parts if isinstance(p, ToolCallPart) and p.tool_name in _WAITS_FOR_ANALYST), None)
        if step
        else None
    )
    return first is None or first.tool_call_id == call.tool_call_id


@dataclass
class _ToolGuard(AbstractCapability[ChatDeps]):
    """Around every chat tool: wait for the analyst, give back the DB session, report a crash as a failed result.

    A tool called in the same step as a question to the analyst doesn't run. A crash becomes a failed result the
    model can work around, instead of ending the analyst's whole turn.
    """

    async def wrap_tool_execute(
        self,
        ctx: RunContext[ChatDeps],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: ValidatedToolArgs,
        handler: WrapToolExecuteHandler,
    ) -> Any:
        if call.tool_name not in _WAITS_FOR_ANALYST and _asked_this_step(ctx):
            return {"note": "Not run: you asked the analyst in this same step. Wait for their answer."}
        if call.tool_name in _WAITS_FOR_ANALYST and not _first_question_of_step(ctx, call):
            return {"skipped": True, "note": "Not run: one question at a time; the analyst sees your first one."}
        try:
            return await handler(args)
        finally:
            await ctx.deps.release()

    async def on_tool_execute_error(
        self,
        ctx: RunContext[ChatDeps],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: ValidatedToolArgs,
        error: Exception,
    ) -> Any:
        logger.opt(exception=error).error(f"Chat tool {call.tool_name} failed")
        raise ToolFailed(
            f"{call.tool_name} failed ({type(error).__name__}). Use another tool or answer from what you have."
        ) from error


async def _without_type_docs(ctx: RunContext[ChatDeps], tool_defs: list[ToolDefinition]) -> list[ToolDefinition]:
    """Drop enum/model class docstrings from tool schemas: the model needs the allowed values, not why they exist."""
    return [
        replace(
            tool_def,
            parameters_json_schema={
                **tool_def.parameters_json_schema,
                "$defs": {
                    name: {key: value for key, value in schema.items() if key != "description"}
                    for name, schema in tool_def.parameters_json_schema["$defs"].items()
                },
            },
        )
        if "$defs" in tool_def.parameters_json_schema
        else tool_def
        for tool_def in tool_defs
    ]


def _paused_for_check_in(then: ToolPrepareFunc[ChatDeps] | None) -> ToolPrepareFunc[ChatDeps]:
    """Hold every tool but ask_user and plan while a guided check-in waits for the analyst, then apply `then`."""

    async def prepare(ctx: RunContext[ChatDeps], tool_def: ToolDefinition) -> ToolDefinition | None:
        if tool_def.name not in ("ask_user", "plan") and awaiting_check_in(ctx):
            return None
        if then is None:
            return tool_def
        prepared = then(ctx, tool_def)
        if isinstance(prepared, ToolDefinition) or prepared is None:
            return prepared
        return await prepared

    return prepare


def _only_if(holds: Callable[[ChatDeps], Awaitable[bool]]) -> ToolPrepareFunc[ChatDeps]:
    """Offer a tool only when the chat's data has something for it (no email tools for a hard drive of photos)."""

    async def prepare(ctx: RunContext[ChatDeps], tool_def: ToolDefinition) -> ToolDefinition | None:
        return tool_def if await holds(ctx.deps) else None

    return prepare


async def _guided_only(ctx: RunContext[ChatDeps], tool_def: ToolDefinition) -> ToolDefinition | None:
    """Proposing searches is for guided chats, once per turn; in auto the agent just runs them."""
    answered = any(
        isinstance(part, ToolReturnPart) and part.tool_name == "plan"
        for message in this_turn(ctx)
        for part in message.parts
    )
    return tool_def if ctx.deps.autonomy == ChatAutonomy.GUIDED and not answered else None


def explain_plan_answers(messages: list[ModelMessage]) -> list[ModelMessage]:
    """Spell out the analyst's answer to a plan, which the browser sends back as bare data."""
    return [
        replace(
            m, parts=[_explained(p) if isinstance(p, ToolReturnPart) and p.tool_name == "plan" else p for p in m.parts]
        )
        if isinstance(m, ModelRequest)
        else m
        for m in messages
    ]


def _explained(part: ToolReturnPart) -> ToolReturnPart:
    answer = part.content if isinstance(part.content, dict) else {}
    if answer.get("instead"):
        note = f"The analyst doesn't want these searches. Instead: {answer['instead']}"
    else:
        note = (
            "The analyst approved these searches (possibly edited). Run each one now with search_text, using "
            "exactly these words and filters, then answer. Don't propose another plan."
        )
    return replace(part, content={"searches": answer.get("searches", []), "note": note})


async def _has_email_or_events(deps: ChatDeps) -> bool:
    return await deps.file_count("email") > 0 or await _has_events(deps)


async def _has_images(deps: ChatDeps) -> bool:
    return await deps.file_count("image") > 0


async def _has_events(deps: ChatDeps) -> bool:
    return (await deps.contents())[1] > 0


async def _with_attached_image(ctx: RunContext[ChatDeps], tool_def: ToolDefinition) -> ToolDefinition | None:
    """Offer face search only for a chat with an attached image (tools are chosen before the history step runs)."""
    attached = attachments_in(ctx.messages)
    return tool_def if ctx.deps.face_model is not None and any(a.is_image for a in attached) else None


async def _with_attachment(ctx: RunContext[ChatDeps], tool_def: ToolDefinition) -> ToolDefinition | None:
    """Offer `read_attachment` only for a chat with an attached file."""
    return tool_def if attachments_in(ctx.messages) else None


def build_agent(*, filter_tools: bool = False) -> Agent[ChatDeps, str]:
    """Construct the chat agent.

    `filter_tools` hides the follow-up entity tools (`read_entity`, `propose`) behind pydantic-ai's built-in
    tool search (`defer_loading=True`) instead of sending every schema up front --
    for a context-constrained model. A deferred tool is still reachable: the model
    calls the framework's own tool search to discover it, at the cost of one round
    trip. Off by default; the search tools are always sent.
    """
    agent: Agent[ChatDeps, str] = Agent(
        # "openai-chat:" (not bare "openai:") keeps this on the Chat Completions API;
        # pydantic-ai routes a bare "openai:" model to the Responses API instead.
        "openai-chat:gpt-4o-mini",
        deps_type=ChatDeps,
        defer_model_check=True,
        # Smaller models occasionally return a bad tool arg; give them a few tries.
        retries=3,
        capabilities=[
            # Empty turns, overload, rate limits and dropped connections: ask the same model again.
            RetryOnModelErrors(max_attempts=3),
            ProcessHistory(processor=read_attachments),
            ProcessHistory(processor=explain_plan_answers),
            ProcessHistory(processor=fit_context),
            # Long chats on a model that summarizes server-side (Claude 5.x): compact near the window's end.
            CompactionThreshold(fraction=0.8),
            NativeCompaction(),
            PrepareTools(_without_type_docs),
            _ToolGuard(),
        ],
    )

    # One instructions function, not static + dynamic parts: those become separate system
    # messages, which Mistral's chat template (local vLLM) rejects.
    @agent.instructions
    def _instructions(ctx: RunContext[ChatDeps]) -> str:
        ids = ctx.deps.access.dataset_ids
        scope = "every dataset" if ids is None else f"the {len(ids)} dataset(s) picked for this chat"
        return (
            f"{INSTRUCTIONS}\n{_steering(ctx.deps)}\nToday is {date.today().isoformat()}. Passages, files, "
            f"mentions and email counts come only from {scope}; nothing outside them exists for this conversation."
        )

    # Tools share ChatDeps' repositories (one DB session each), and an AsyncSession can't
    # run two queries at once -- so when the model asks for several calls in one turn,
    # run them one after another rather than in parallel.
    def register(
        tool: Callable[..., Awaitable[Any]], prepare: ToolPrepareFunc[ChatDeps] | None = None, **options: Any
    ) -> None:
        agent.tool(sequential=True, prepare=_paused_for_check_in(prepare), **options)(tool)

    register(describe_data)
    register(search_files)
    register(search_text, prepare=_unless_looping)
    register(search_events, prepare=_only_if(_has_events))
    register(search_images, prepare=_only_if(_has_images))
    register(search_faces, prepare=_with_attached_image)
    register(read_attachment, prepare=_with_attachment)
    register(timeline, prepare=_only_if(_has_email_or_events))
    register(plan, prepare=_guided_only)
    for tool in (search_entity, search_graph, ask_user, read_file):
        register(tool)
    for tool in (read_entity, propose):
        register(tool, defer_loading=filter_tools)

    return agent
