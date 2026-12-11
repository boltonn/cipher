"""Run the chat agent in-process on a set of questions and report how each run went.

Per question: seconds, model steps, the tool calls made, searches sent with no words, the peak
prompt size (vs. the model's window) and any error, plus the answer's opening. The full trace
of every run goes to `--out` as JSON lines. Uses the backend's configured LLM (`LLM__*` in .env)
and the same tools, prompt and context handling as `/chat`; nothing is written to the database.

Write the questions before tuning anything and keep them out of the prompt, so the agent isn't
fitted to them.

    set -a && . ./.env && set +a
    uv run --package cipher-api python scripts/benchmarks/eval_agent.py --dataset <dataset-id> --question "Any money problems?"
    uv run --package cipher-api python scripts/benchmarks/eval_agent.py --dataset <id> --questions questions.txt --out runs.jsonl
"""

import argparse
import asyncio
import json
import time
from contextlib import AsyncExitStack
from pathlib import Path
from unittest.mock import MagicMock

from clir.api.deps import AsyncTextEmbeddingModel
from clir.settings import Settings as TextModelSettings
from pydantic_ai import DeferredToolRequests, capture_run_messages
from pydantic_ai.messages import ModelResponse, ThinkingPart, ToolCallPart, ToolReturnPart
from setfitcv.api.deps import AsyncImageEmbeddingModel
from setfitcv.settings import Settings as ImageModelSettings

from cipher.api.agent import ChatDeps, build_agent, build_model, resolve_llm_settings
from cipher.api.deps.access import DatasetAccess
from cipher.api.deps.elasticsearch import get_text_chunk_repository
from cipher.api.deps.postgres import get_session
from cipher.api.settings import Settings
from cipher.datastores.postgres.repositories.dataset import PostgresDatasetRepository
from cipher.datastores.postgres.repositories.dataset_profile import PostgresDatasetProfileRepository
from cipher.datastores.postgres.repositories.entity import PostgresEntityRepository
from cipher.datastores.postgres.repositories.entity_match import PostgresEntityMatchRepository
from cipher.datastores.postgres.repositories.entity_relationship import PostgresGraphRepository
from cipher.datastores.postgres.repositories.event import PostgresEventRepository
from cipher.datastores.postgres.repositories.extracted_text import PostgresExtractedTextRepository
from cipher.datastores.postgres.repositories.file import PostgresFileRepository
from cipher.datastores.postgres.repositories.image import PostgresImageRepository
from cipher.datastores.postgres.repositories.mention import PostgresMentionRepository
from cipher.datastores.postgres.repositories.person import PostgresPersonRepository

REPOSITORIES = {
    "persons": PostgresPersonRepository,
    "datasets": PostgresDatasetRepository,
    "dataset_profiles": PostgresDatasetProfileRepository,
    "files": PostgresFileRepository,
    "images": PostgresImageRepository,
    "events": PostgresEventRepository,
    "entities": PostgresEntityRepository,
    "entity_matches": PostgresEntityMatchRepository,
    "mentions": PostgresMentionRepository,
    "graph": PostgresGraphRepository,
    "extracted_text": PostgresExtractedTextRepository,
}


async def run_question(question: str, *, dataset_ids: list[str], models: dict) -> dict:
    """One agent run on a fresh set of sessions (one per repository, as the API route does)."""
    agent = build_agent()
    model = build_model(resolve_llm_settings(Settings().llm, None))
    async with AsyncExitStack() as stack:
        chunk_repositories = get_text_chunk_repository(MagicMock())
        chunks = await chunk_repositories.__anext__()
        stack.push_async_callback(chunk_repositories.aclose)
        repositories = {
            name: repository(session=await stack.enter_async_context(get_session()))
            for name, repository in REPOSITORIES.items()
        }
        deps = ChatDeps(
            access=DatasetAccess(user=MagicMock(), dataset_ids=frozenset(dataset_ids)),
            chunks=chunks,
            embedding_model=models["text"],
            image_model=models["image"],
            **repositories,
        )
        started = time.perf_counter()
        error, output = None, ""
        with capture_run_messages() as messages:
            try:
                result = await agent.run(question, model=model, deps=deps, output_type=[str, DeferredToolRequests])
                output = result.output if isinstance(result.output, str) else repr(result.output)
            except Exception as exc:  # noqa: BLE001 -- a failed run is a result
                error = f"{type(exc).__name__}: {exc}"[:300]
    responses = [m for m in messages if isinstance(m, ModelResponse)]
    calls = [p for m in responses for p in m.parts if isinstance(p, ToolCallPart)]
    trace = [
        {"call": p.tool_name, "args": p.args_as_dict()}
        if isinstance(p, ToolCallPart)
        else {"return": p.tool_name, "chars": len(p.model_response_str())}
        if isinstance(p, ToolReturnPart)
        else {"thinking_chars": len(p.content)}
        for m in messages
        for p in m.parts
        if isinstance(p, ToolCallPart | ToolReturnPart | ThinkingPart)
    ]
    return {
        "question": question,
        "seconds": round(time.perf_counter() - started),
        "steps": len(responses),
        "tools": [p.tool_name for p in calls],
        "searches_without_words": sum(
            p.tool_name == "search_passages" and not (p.args_as_dict().get("query") or "").strip() for p in calls
        ),
        "peak_prompt_tokens": max((m.usage.input_tokens for m in responses if m.usage), default=0),
        "error": error,
        "answer": output,
        "trace": trace,
    }


async def main() -> None:
    """Run every question and print a one-paragraph report per run."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", action="append", required=True, help="Dataset id the chat is scoped to")
    parser.add_argument("--question", action="append", default=[], help="A question (repeatable)")
    parser.add_argument("--questions", type=Path, help="A file with one question per line")
    parser.add_argument("--out", type=Path, help="Write every run's full trace here (JSON lines)")
    args = parser.parse_args()
    questions = args.question + (
        [line.strip() for line in args.questions.read_text().splitlines() if line.strip()] if args.questions else []
    )
    models = {
        "text": AsyncTextEmbeddingModel(model_dir=TextModelSettings().model_dir, device="cpu"),
        "image": AsyncImageEmbeddingModel(model_dir=ImageModelSettings().model_dir, device="cpu"),
    }
    with args.out.open("w") if args.out else open("/dev/null", "w") as out:
        for question in questions:
            run = await run_question(question, dataset_ids=args.dataset, models=models)
            out.write(json.dumps(run, default=str) + "\n")
            out.flush()
            print(
                f"\n=== {question}\n{run['seconds']}s · {run['steps']} steps · peak {run['peak_prompt_tokens']} tokens · "
                f"no-word searches {run['searches_without_words']}"
                + (f" · ERROR {run['error']}" if run["error"] else "")
                + f"\ntools: {', '.join(run['tools'])}\n{run['answer'][:600]}",
                flush=True,
            )


if __name__ == "__main__":
    asyncio.run(main())
