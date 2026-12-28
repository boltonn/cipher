"""On a GPU the local LLM shares, a step makes room for what it needs before its command runs."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from cipher.orchestration.worker import _RUN_STEP, Worker
from cipher.schemas.ingestion.run_plan import StepPool


def _worker(*, is_gpu_shared: bool) -> Worker:
    return Worker(
        pool=StepPool.GPU,
        slots=1,
        gpus=["0"],
        caps={"llm": 1},
        max_hosts_per_step=1,
        is_strict_version=False,
        poll_seconds=10,
        log_dir=Path("logs"),
        is_gpu_shared=is_gpu_shared,
    )


def _step(*, pool: str, services: list[str] | None, enrichment_type: str = "text_summarization") -> SimpleNamespace:
    return SimpleNamespace(pool=pool, services=services, enrichment_type=enrichment_type)


@pytest.fixture(autouse=True)
def _no_database(monkeypatch):
    monkeypatch.setattr("cipher.orchestration.worker.get_async_engine_from_settings", lambda: None)


@pytest.mark.parametrize(
    ("pool", "services", "expected"),
    [
        ("gpu", [], "make_room(for_llm=False)"),
        ("cpu", ["llm"], "make_room(for_llm=True)"),
        ("gpu", ["llm"], "make_room(for_llm=True)"),
    ],
)
def test_shared_gpu_step_makes_room_first(pool, services, expected):
    code = _worker(is_gpu_shared=True)._step_code(_step(pool=pool, services=services))
    assert expected in code and code.endswith(_RUN_STEP)
    compile(code, "step", "exec")


def test_cpu_steps_and_separate_gpus_are_left_alone():
    assert _worker(is_gpu_shared=True)._step_code(_step(pool="cpu", services=None)) == _RUN_STEP
    assert _worker(is_gpu_shared=False)._step_code(_step(pool="gpu", services=[])) == _RUN_STEP


@pytest.mark.parametrize("enrichment_type", ["emblem_detection", "identity_document"])
def test_steps_that_may_find_nothing_to_read_start_the_llm_themselves(enrichment_type):
    """Most folders hold no logos or IDs."""
    step = _step(pool="cpu", services=["llm"], enrichment_type=enrichment_type)
    assert _worker(is_gpu_shared=True)._step_code(step) == _RUN_STEP
