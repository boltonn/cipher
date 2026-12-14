from types import SimpleNamespace

from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from cipher.api.agent.core import _CONTEXT_BUDGET_CHARS, _KEPT_THINKING_STEPS, _ToolGuard, fit_context

CITATION = {
    "kind": "email",
    "fileId": "f" * 36,
    "chunkId": "c" * 36,
    "score": 0.9,
    "href": "/files/x",
    "displayName": "Re: trip",
    "snippet": "x" * 700,
    "sentTo": [f"p{i}@example.com" for i in range(9)],
}


def _long_run(steps: int) -> list:
    messages = [ModelRequest(parts=[UserPromptPart(content="question")])]
    for step in range(steps):
        call_id = f"call-{step}"
        messages.append(
            ModelResponse(
                parts=[ThinkingPart(content="t" * 3000), ToolCallPart(tool_name="search", tool_call_id=call_id)]
            )
        )
        messages.append(
            ModelRequest(
                parts=[ToolReturnPart(tool_name="search", content={"citations": [CITATION] * 10}, tool_call_id=call_id)]
            )
        )
    return messages


def _parts(messages: list, kind: type) -> list:
    return [part for message in messages for part in message.parts if isinstance(part, kind)]


def test_fit_context_stays_in_budget_and_keeps_latest_result():
    """A long tool loop is cut to the budget, oldest results first, keeping the latest steps' reasoning."""
    fitted = fit_context(None, _long_run(steps=8))
    returns, thinking = _parts(fitted, ToolReturnPart), _parts(fitted, ThinkingPart)
    size = sum(len(part.model_response_str()) for part in returns) + sum(len(part.content) for part in thinking)

    assert size <= _CONTEXT_BUDGET_CHARS
    assert len(thinking) == _KEPT_THINKING_STEPS
    assert isinstance(returns[-1].content, dict)
    assert isinstance(returns[0].content, str)


def test_fit_context_compacts_citations_for_the_model_only():
    """The model sees citations without card-only fields; the streamed originals are untouched."""
    original = _long_run(steps=1)
    citation = _parts(fit_context(None, original), ToolReturnPart)[0].content["citations"][0]

    assert not {"score", "chunkId", "href"} & citation.keys()
    assert citation["sentTo"][-1] == "+6 more"
    assert "score" in _parts(original, ToolReturnPart)[0].content["citations"][0]


def test_fit_context_budget_follows_the_model_window():
    """A model with a large window keeps every result; Gemma's 24k window trims like the default budget."""
    run = _long_run(steps=8)
    large = SimpleNamespace(model=SimpleNamespace(context_window=1_000_000))
    gemma = SimpleNamespace(model=SimpleNamespace(context_window=24_576))

    assert all(isinstance(part.content, dict) for part in _parts(fit_context(large, run), ToolReturnPart))
    assert isinstance(_parts(fit_context(gemma, run), ToolReturnPart)[0].content, str)


async def test_a_failing_tool_reports_instead_of_ending_the_turn():
    """An unexpected error reaches the model as a failed result, the turn goes on, and the session is released."""
    released: list[bool] = []

    class Deps:
        async def release(self) -> None:
            released.append(True)

    seen: list[ToolReturnPart] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returns = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
        if not returns:
            return ModelResponse(parts=[ToolCallPart(tool_name="broken", args={}, tool_call_id="c1")])
        seen.extend(returns)
        return ModelResponse(parts=[TextPart(content="answered anyway")])

    agent = Agent(FunctionModel(model), deps_type=Deps, capabilities=[_ToolGuard()])

    @agent.tool
    async def broken(ctx) -> dict:
        raise AttributeError("bug")

    result = await agent.run("q", deps=Deps())

    assert result.output == "answered anyway"
    assert seen[0].outcome == "failed"
    assert "broken failed (AttributeError)" in seen[0].model_response_str()
    assert released == [True]
