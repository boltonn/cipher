"""Short LLM outages (dropped connection, rate limit, overload) are waited out; a lasting one stops the step."""

import asyncio
from typing import cast

import httpx2
import pytest
from openai import APIConnectionError, APITimeoutError, AsyncOpenAI, BadRequestError, RateLimitError
from pyprompt import runner

from cipher.schemas.interaction.llm import LlmUnreachableError

_REQUEST = httpx2.Request("POST", "http://llm.test/v1/chat/completions")


def _status_error(error_cls, status: int, headers: dict[str, str] | None = None):
    response = httpx2.Response(status, headers=headers or {}, request=_REQUEST)
    return error_cls("error", response=response, body=None)


class _Completions:
    def __init__(self, failures: list[Exception], *, fail_forever: bool = False):
        self.failures = failures
        self.fail_forever = fail_forever
        self.calls = 0

    async def create(self, **request):
        self.calls += 1
        if self.fail_forever:
            raise APIConnectionError(request=_REQUEST)
        if self.failures:
            raise self.failures.pop(0)
        return "completion"


class _Client:
    base_url = "http://llm.test/v1/"

    def __init__(self, failures: list[Exception] = [], *, fail_forever: bool = False):  # noqa: B006
        self.chat = type("Chat", (), {"completions": _Completions(list(failures), fail_forever=fail_forever)})()


@pytest.fixture(autouse=True)
def fake_clock(monkeypatch):
    """Sleeping advances a fake clock instead of waiting; returns the pauses taken."""
    now, pauses = [0.0], []

    async def sleep(seconds):
        pauses.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(runner.asyncio, "sleep", sleep)
    monkeypatch.setattr(runner.time, "monotonic", lambda: now[0])
    runner._down_since.clear()
    return pauses


def _complete(client: _Client, **kwargs):
    return asyncio.run(runner._complete(cast(AsyncOpenAI, client), model="m", **kwargs))


def test_dropped_connection_is_sent_again():
    client = _Client([APIConnectionError(request=_REQUEST)] * 3)
    assert _complete(client) == "completion"
    assert client.chat.completions.calls == 4


def test_rate_limit_waits_as_long_as_the_server_asks(fake_clock):
    client = _Client([_status_error(RateLimitError, 429, {"retry-after": "7"})])
    assert _complete(client) == "completion"
    assert fake_clock == [7.0]


def test_timeout_and_bad_request_are_not_sent_again():
    for error in (APITimeoutError(request=_REQUEST), _status_error(BadRequestError, 400)):
        client = _Client([error])
        with pytest.raises(type(error)):
            _complete(client)
        assert client.chat.completions.calls == 1


def test_a_lasting_outage_stops_the_step(fake_clock):
    client = _Client(fail_forever=True)
    with pytest.raises(LlmUnreachableError):
        _complete(client, outage_seconds=300)
    assert 300 <= sum(fake_clock) < 331
    assert max(fake_clock) <= 30


def test_a_call_that_gets_through_ends_the_outage():
    _complete(_Client([APIConnectionError(request=_REQUEST)]))
    assert not runner._down_since
