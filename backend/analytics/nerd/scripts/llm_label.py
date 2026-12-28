"""Label texts with a local LLM per ``labeling-guide.md``, for nerd training data.

Reads JSONL rows with ``doc_id`` and ``text`` (``gold.py export`` writes them), splits long texts at
paragraph breaks, asks the model for ``{text, label}`` pairs in order of appearance, and maps each
back to exact character offsets (a string the text doesn't contain is dropped). Appends each text as it
finishes (a rerun skips texts already in ``--out``) in the gold JSONL shape, so ``gold.py score --predictions`` grades it.

Local models only (``LLM__BASE_URL`` / ``LLM__MODEL`` / ``VLLM_API_KEY`` from the backend ``.env``)::

    uv run --no-sync python analytics/nerd/scripts/llm_label.py ~/data/ner/gold/gold.jsonl --out ~/data/ner/gold/llm.jsonl
"""

import argparse
import asyncio
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger
from openai import APIError, AsyncOpenAI
from openai.types.shared_params import ResponseFormatJSONSchema
from pyprompt.offsets import OffsetResolver
from tqdm.asyncio import tqdm

GUIDE = Path(__file__).resolve().parent.parent / "labeling-guide.md"
LABELS = ["person.name", "organization.name", "product.name", "location.name", "location.address"]
SCHEMA = {
    "type": "object",
    "properties": {
        "entities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"text": {"type": "string"}, "label": {"type": "string", "enum": LABELS}},
                "required": ["text", "label"],
            },
        }
    },
    "required": ["entities"],
}
RESPONSE_FORMAT: ResponseFormatJSONSchema = {
    "type": "json_schema",
    "json_schema": {"name": "entities", "schema": SCHEMA},
}
INSTRUCTIONS = (
    "You label named entities for a training set. Follow this guide exactly.\n\n{guide}\n\n"
    "Return every entity in the text in order of appearance, repeats included, as JSON "
    '{{"entities": [{{"text": ..., "label": ...}}]}}. `text` is copied character for character from '
    "the text (same case, spacing and punctuation); never fix, expand or translate it."
)


def segments(text: str, *, max_chars: int) -> list[tuple[int, str]]:
    """`(offset, piece)` pieces of at most `max_chars`, cut at paragraph, then line, then space breaks."""
    pieces: list[tuple[int, str]] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        if end < len(text):
            window = text[start:end]
            cut = max(window.rfind("\n\n"), -1)
            cut = cut if cut > max_chars // 2 else window.rfind("\n")
            cut = cut if cut > max_chars // 2 else window.rfind(" ")
            end = start + cut if cut > 0 else end
        pieces.append((start, text[start:end]))
        start = end
    return pieces


async def label_piece(client: AsyncOpenAI, *, model: str, system: str, piece: str) -> list[dict]:
    """The model's `{text, label}` entities for one piece; none when it returns malformed output or fails twice."""
    for attempt in range(2):
        try:
            return await _label_piece_once(client, model=model, system=system, piece=piece)
        except APIError as error:
            logger.warning(f"labelling a piece failed (attempt {attempt + 1}): {error}")
    return []


async def _label_piece_once(client: AsyncOpenAI, *, model: str, system: str, piece: str) -> list[dict]:
    completion = await client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": piece}],
        temperature=0.0,
        max_tokens=2048,
        response_format=RESPONSE_FORMAT,
        extra_body={"chat_template_kwargs": {"enable_thinking": False}},
    )
    try:
        return json.loads(completion.choices[0].message.content or "{}").get("entities", [])
    except json.JSONDecodeError:
        return []


async def label_text(
    client: AsyncOpenAI, *, model: str, system: str, text: str, max_chars: int, limit: asyncio.Semaphore
) -> tuple[list[dict], int]:
    """Spans for one text, and how many returned strings were not found in it."""
    spans: list[dict] = []
    missing = 0
    for offset, piece in segments(text, max_chars=max_chars):
        async with limit:
            entities = await label_piece(client, model=model, system=system, piece=piece)
        resolver = OffsetResolver(piece)
        for entity in entities:
            located = resolver.locate(entity["text"]) if entity.get("label") in LABELS else None
            if located is None:
                missing += 1
                continue
            spans.append({"start": offset + located[0], "end": offset + located[1], "label": entity["label"]})
    return sorted(spans, key=lambda s: (s["start"], s["end"])), missing


async def main_async(*, source: Path, out: Path, max_chars: int, concurrency: int) -> None:
    """Label every row of `source` into `out`."""
    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    client = AsyncOpenAI(base_url=os.environ["LLM__BASE_URL"], api_key=os.environ.get("VLLM_API_KEY") or "local")
    model = os.environ["LLM__MODEL"]
    system = INSTRUCTIONS.format(guide=GUIDE.read_text())
    done = (
        {json.loads(line)["doc_id"] for line in out.read_text().split("\n") if line.strip()} if out.exists() else set()
    )
    rows = [
        r for line in source.read_text().split("\n") if line.strip() and (r := json.loads(line))["doc_id"] not in done
    ]
    limit = asyncio.Semaphore(concurrency)
    began = time.perf_counter()
    spans_total = missing_total = 0
    with out.open("a") as f:

        async def one(row: dict) -> None:
            nonlocal spans_total, missing_total
            spans, missing = await label_text(
                client, model=model, system=system, text=row["text"], max_chars=max_chars, limit=limit
            )
            spans_total, missing_total = spans_total + len(spans), missing_total + missing
            f.write(json.dumps({"doc_id": row["doc_id"], "model": model, "spans": spans}, ensure_ascii=False) + "\n")
            f.flush()

        await tqdm.gather(*(one(row) for row in rows), mininterval=30)
    elapsed = time.perf_counter() - began
    chars = sum(len(r["text"]) for r in rows)
    print(
        f"{len(rows)} texts ({len(done)} already done), {spans_total} spans, {missing_total} strings not in the "
        f"text; {elapsed:.0f} s ({chars / max(elapsed, 1e-9):,.0f} chars/s) -> {out}"
    )


def main() -> None:
    """Parse arguments and label."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-chars", type=int, default=1500)
    parser.add_argument("--concurrency", type=int, default=16)
    args = parser.parse_args()
    asyncio.run(main_async(source=args.source, out=args.out, max_chars=args.max_chars, concurrency=args.concurrency))


if __name__ == "__main__":
    main()
