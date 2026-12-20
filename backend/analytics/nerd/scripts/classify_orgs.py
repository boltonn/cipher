r"""Sort every organization name in LLM-labelled text with a local LLM, for ``synth.py swap --org-kinds``.

Kinds: organization, product, person, place or not a name; the swap relabels the spans to match.
A company name stays an organization even when it names the company's service ("watch it on Netflix"); a product
is a named offering that is more than the company's name ("Amazon Alexa", "Razer Blade 16", "Gmail"). Each name is
shown with up to three snippets from different texts. Verdicts go to `--out` (resumable), one per name.

Local Gemma only (``LLM__BASE_URL`` / ``LLM__MODEL`` / ``VLLM_API_KEY`` from the backend ``.env``)::

    uv run --no-sync python analytics/nerd/scripts/classify_orgs.py \
        ~/data/ner/rag/texts.jsonl ~/data/ner/rag/labels.jsonl --extra-labels ~/data/ner/rag/v3.jsonl \
        --out ~/data/ner/rag/org_kinds.jsonl
"""

import argparse
import asyncio
import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from loguru import logger
from nerd.data.pii_swap import ORG, clean_spans
from openai import APIError, AsyncOpenAI
from pydantic import BaseModel, ValidationError
from synth import merged, read_spans
from tqdm.asyncio import tqdm

Kind = Literal["organization", "product", "person", "place", "not_a_name"]
PROMPT = (
    "An entity tagger marked the name below as an ORGANIZATION in these email snippets. Say what it is.\n"
    "- organization: a company, brand, agency, school, team, publisher, band or other group. A company's own name "
    'stays an organization even when it means the company\'s app, site or service ("watch it on Netflix", '
    '"ordered from Amazon", "Duolingo reminder").\n'
    "- product: a named product, app, device, model, plan, subscription, game, show, course or software that is "
    'more than the company\'s own name ("Amazon Alexa", "Google Play", "Razer Blade 16", "Netflix Premium", '
    '"Gmail", "Adobe Captivate", "MyChart").\n'
    "- person, place: a person's name or a place (city, country, street, building).\n"
    "- not_a_name: a common word or phrase, a job title, a department, a fragment of a name, or anything else.\n"
    "Name: {name}\n{snippets}"
)


class Verdict(BaseModel):
    """What one organization-labelled name really is."""

    kind: Kind


def org_snippets(
    *, texts_path: Path, labels_path: Path, extra_path: Path | None, extra_min_score: float, per_name: int = 3
) -> tuple[Counter[str], dict[str, list[str]]]:
    """Each organization-labelled name's mention count and up to `per_name` snippets from different texts."""
    labels = read_spans(labels_path)
    extra = read_spans(extra_path, min_score=extra_min_score) if extra_path else {}
    counts: Counter[str] = Counter()
    snippets: dict[str, list[str]] = defaultdict(list)
    for line in texts_path.read_text().split("\n"):
        if not line.strip() or (row := json.loads(line))["doc_id"] not in labels:
            continue
        text = row["text"]
        seen: set[str] = set()
        for span in clean_spans(text, merged(labels[row["doc_id"]], extra.get(row["doc_id"], []))):
            name = text[span.start : span.end]
            if span.label != ORG or len(name) < 2:
                continue
            counts[name] += 1
            if name not in seen and len(snippets[name]) < per_name:
                seen.add(name)
                snippet = text[max(0, span.start - 150) : span.end + 150].replace("\n", " ")
                snippets[name].append(f"...{snippet}...")
    return counts, snippets


async def classify(client: AsyncOpenAI, *, model: str, name: str, snippets: list[str]) -> Kind | None:
    """The model's verdict for one name, or None after two failed calls."""
    content = PROMPT.format(name=name, snippets="\n".join(f"Snippet: {s}" for s in snippets))
    for attempt in range(2):
        try:
            completion = await client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": content}],
                temperature=0,
                max_tokens=30,
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "verdict", "schema": Verdict.model_json_schema()},
                },
                extra_body={"chat_template_kwargs": {"enable_thinking": False}},
            )
            return Verdict.model_validate_json(completion.choices[0].message.content or "").kind
        except (APIError, ValidationError) as error:
            logger.warning(f"classify failed (attempt {attempt + 1}): {error}")
    return None


async def main_async(
    *, texts_path: Path, labels_path: Path, extra_path: Path | None, extra_min_score: float, out: Path, concurrency: int
) -> None:
    """Classify every organization-labelled name not yet in `out`."""
    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    client = AsyncOpenAI(base_url=os.environ["LLM__BASE_URL"], api_key=os.environ.get("VLLM_API_KEY") or "local")
    counts, snippets = org_snippets(
        texts_path=texts_path, labels_path=labels_path, extra_path=extra_path, extra_min_score=extra_min_score
    )
    done = {json.loads(line)["name"] for line in out.read_text().split("\n") if line.strip()} if out.exists() else set()
    todo = [name for name, _ in counts.most_common() if name not in done]
    logger.info(f"{len(counts)} names, {len(done)} done, {len(todo)} to classify")
    limit = asyncio.Semaphore(concurrency)

    async def one(name: str) -> None:
        async with limit:
            kind = await classify(client, model=os.environ["LLM__MODEL"], name=name, snippets=snippets[name])
        if kind:
            with out.open("a") as handle:
                handle.write(
                    json.dumps({"name": name, "kind": kind, "mentions": counts[name]}, ensure_ascii=False) + "\n"
                )

    await tqdm.gather(*(one(n) for n in todo), desc="classify", mininterval=30)
    kinds: Counter[str] = Counter()
    for line in out.read_text().split("\n"):
        if line.strip():
            row = json.loads(line)
            kinds[row["kind"]] += row["mentions"]
    logger.info(f"mentions by kind: {dict(kinds)}")


def main() -> None:
    """Parse arguments and classify."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("texts", type=Path)
    parser.add_argument("labels", type=Path)
    parser.add_argument("--extra-labels", type=Path, help="a second labeller's spans, added where the first has none")
    parser.add_argument("--extra-min-score", type=float, default=0.9)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--concurrency", type=int, default=32)
    args = parser.parse_args()
    asyncio.run(
        main_async(
            texts_path=args.texts,
            labels_path=args.labels,
            extra_path=args.extra_labels,
            extra_min_score=args.extra_min_score,
            out=args.out,
            concurrency=args.concurrency,
        )
    )


if __name__ == "__main__":
    main()
