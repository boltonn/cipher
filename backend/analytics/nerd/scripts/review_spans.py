r"""Find the spans a nerd model and the labels disagree on, and let the local LLM decide which labelling is right.

Labels the model contradicts are where label mistakes hide: in training data (labels the model would not learn)
and in a gold set. For each text, the labels (made consistent the way ``synth.py bio`` does, so these are the
labels training sees) are compared with the model's spans (addresses made whole, as the pipeline does). Spans in
both agree; the rest are grouped into disagreements (spans that overlap each other). Gemma gets each one in
context with the two labellings, and the ``labeling-guide.md``, and answers which is right or gives the right
entities itself; it is asked twice, with the labellings in both orders, and a label changes only when both answers
agree.

Writes ``<out-dir>/<name>.jsonl`` (rows with corrected spans; their labels are final, so run ``synth.py bio``
on them without ``--orgs`` / ``--products`` / ``--org-kinds``), ``<name>.decisions.jsonl`` (one verdict per
disagreement, resumable) and ``<name>.predicted.jsonl`` (the model's spans, reused on a rerun). ``--dry-run``
only counts disagreements.

Local models only (``LLM__BASE_URL`` / ``LLM__MODEL`` / ``VLLM_API_KEY`` from the backend ``.env``)::

    CUDA_VISIBLE_DEVICES=0 uv run --no-sync python analytics/nerd/scripts/review_spans.py \\
        ~/data/ner/rag/swapped.r11.jsonl --model-dir ~/nerd/deps/nerd-canon-v4-candidate11 \\
        --out-dir ~/data/ner/rag/reviewed.r12 --orgs ~/data/ner/rag/orgs.r11.json \\
        --products ~/data/ner/rag/products.r11.json --org-kinds ~/data/ner/rag/org_kinds.jsonl
"""

import argparse
import asyncio
import json
import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from loguru import logger
from nerd.data.pii_swap import ADDRESS, ORG, PERSON, PLACE, PRODUCT, Span, relabel_orgs
from openai import APIError, AsyncOpenAI
from pydantic import BaseModel, Field, ValidationError
from synth import consistent, read_kinds, whole_addresses
from tqdm.asyncio import tqdm

GUIDE = Path(__file__).resolve().parent.parent / "labeling-guide.md"
LABELS = {PERSON: "person", ORG: "organization", PRODUCT: "product", PLACE: "place", ADDRESS: "address"}
Choice = Literal["first", "second", "neither"]
INSTRUCTIONS = (
    "You check named-entity labels for a training set against this guide.\n\n{guide}\n\n"
    "You get a passage in which one part is marked with ⟦ and ⟧, and two different labellings of the "
    "entities inside the marked part. Decide which labelling follows the guide: first, second, or neither. "
    "With neither, list the right entities inside the marked part in order, each with its text copied "
    "character for character from the passage and its label (an empty list when nothing there is an entity). "
    "Judge only the marked part; people and addresses may be made up, so judge them by how they are written.\n\n"
    "Rules people most often get wrong:\n"
    "- Roads, highways, routes and exits are places: `Route 141`, `I-95 North`, `Basin Rd`.\n"
    "- Buildings, rooms, venues and test centers are places: `East Tower Community Room`.\n"
    "- A company's own name is an organization wherever it appears, also as an app or service: `Quillpay`, "
    "`your Quillpay account`, `pay with Quillpay`.\n"
    "- A named offering with more than the company's name is a product: `Quillpay Debit Card`, `Acme Cloud`, "
    "`QuillX`; software and AI models are products.\n"
    "- A person span is the whole name as written (`calvin wexley`, not `wexley`); a username used to greet or "
    "sign is a person.\n"
    "- Never include `the`, `'s` or punctuation around a name.\n"
    "- Web addresses and domains (`acme.com`, `acme.com/help`) and handles (`@gwexley`, `u/gwexley`, "
    "`r/datasets`) are not entities."
)
_NOT_A_NAME = re.compile(r"[\w-]\.(?:com|org|net|edu|gov|io|co|ai|uk|de|ru)\b|/|^@|^u/|^r/", re.IGNORECASE)


class Entity(BaseModel):
    """One entity as the reviewer writes it."""

    text: str
    label: Literal["person", "organization", "product", "place", "address"]


class Verdict(BaseModel):
    """The reviewer's answer for one disagreement."""

    choice: Choice
    entities: list[Entity] = Field(default=[])


@dataclass(frozen=True)
class Disagreement:
    """Labels and model spans that overlap each other but don't all match."""

    start: int
    end: int
    labelled: tuple[Span, ...]
    predicted: tuple[Span, ...]

    @property
    def key(self) -> str:
        """Stable id within its text."""
        return f"{self.start}:{self.end}"


def _group(members: list[tuple[Span, bool]], *, end: int) -> Disagreement:
    return Disagreement(
        start=min(s.start for s, _ in members),
        end=end,
        labelled=tuple(s for s, is_label in members if is_label),
        predicted=tuple(s for s, is_label in members if not is_label),
    )


def disagreements(labelled: list[Span], predicted: list[Span]) -> list[Disagreement]:
    """Groups of overlapping spans, from both sides, where the two sides don't match exactly."""
    agreed = {(s.start, s.end, s.label) for s in labelled} & {(s.start, s.end, s.label) for s in predicted}
    pending = sorted(
        [(s, True) for s in labelled if (s.start, s.end, s.label) not in agreed]
        + [(s, False) for s in predicted if (s.start, s.end, s.label) not in agreed],
        key=lambda pair: (pair[0].start, pair[0].end),
    )
    groups: list[Disagreement] = []
    members: list[tuple[Span, bool]] = []
    end = -1
    for span, is_label in pending:
        if members and span.start >= end:
            groups.append(_group(members, end=end))
            members = []
        end = max(end, span.end) if members else span.end
        members.append((span, is_label))
    if members:
        groups.append(_group(members, end=end))
    return groups


def passage(text: str, *, start: int, end: int, context: int = 300) -> str:
    """The marked part with up to `context` characters around it, cut at line breaks where it can."""
    low, high = max(start - context, 0), min(end + context, len(text))
    left = text.find("\n", low, start) + 1 or low
    right = text.rfind("\n", end, high)
    right = right if right >= 0 else high
    return f"{text[left:start]}⟦{text[start:end]}⟧{text[end:right]}"


def _flat(span: Span) -> list:
    return [span.start, span.end, span.label]


def listing(text: str, spans: tuple[Span, ...]) -> str:
    """The spans as `"text" (label)` lines, or `(no entities)`."""
    lines = [f'- "{text[s.start : s.end]}" ({LABELS[s.label]})' for s in spans]
    return "\n".join(lines) or "(no entities)"


def located(text: str, *, start: int, end: int, entities: list[Entity]) -> list[Span] | None:
    """The reviewer's entities as spans inside `[start, end)`, in order; None when one can't be found there."""
    by_name = {name: label for label, name in LABELS.items()}
    spans: list[Span] = []
    pos = start
    for entity in entities:
        found = text.find(entity.text, pos, end)
        if not entity.text.strip() or found < 0:
            return None
        spans.append(Span(found, found + len(entity.text), by_name[entity.label]))
        pos = found + len(entity.text)
    return spans


async def judge(
    client: AsyncOpenAI, *, model: str, system: str, text: str, item: Disagreement, flip: bool
) -> Verdict | None:
    """The reviewer's verdict (first/second meaning labels/model, already unflipped), or None after two failures."""
    sides = (item.predicted, item.labelled) if flip else (item.labelled, item.predicted)
    prompt = (
        f"Passage:\n{passage(text, start=item.start, end=item.end)}\n\n"
        f"First labelling:\n{listing(text, sides[0])}\n\nSecond labelling:\n{listing(text, sides[1])}"
    )
    for attempt in range(2):
        try:
            completion = await client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                temperature=0.0,
                max_tokens=512,
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "verdict", "schema": Verdict.model_json_schema()},
                },
                extra_body={"chat_template_kwargs": {"enable_thinking": False}},
            )
            verdict = Verdict.model_validate_json(completion.choices[0].message.content or "")
        except (APIError, ValidationError) as error:
            logger.warning(f"judging failed (attempt {attempt + 1}): {error}")
            continue
        if flip and verdict.choice != "neither":
            verdict.choice = "second" if verdict.choice == "first" else "first"
        return verdict
    return None


async def agreed(
    client: AsyncOpenAI, *, model: str, system: str, text: str, item: Disagreement
) -> Verdict | None:
    """The verdict when the reviewer gives the same answer with the labellings in both orders, else None."""
    one, other = await asyncio.gather(
        *(judge(client, model=model, system=system, text=text, item=item, flip=flip) for flip in (False, True))
    )
    if one is None or other is None or one.choice != other.choice:
        return None
    if one.choice == "neither" and [(e.text, e.label) for e in one.entities] != [
        (e.text, e.label) for e in other.entities
    ]:
        return None
    return one


def labels_of(row: dict, *, orgs: frozenset[str], products: frozenset[str], kinds: dict[str, str]) -> list[Span]:
    """The row's spans as `synth.py bio` would train on them."""
    text = row["text"]
    spans = [
        Span(s["start"], s["end"], s["label"])
        for s in row["spans"]
        if s["label"] in LABELS and text[s["start"] : s["end"]].strip()
    ]
    if orgs or products or kinds:
        spans = consistent(text, relabel_orgs(text, spans, kinds=kinds), orgs=orgs, products=products)
    return [s for s in spans if text[s.start : s.end].strip()]


def predictions(rows: list[dict], *, model_dir: Path, cache: Path) -> dict[str, list[Span]]:
    """The model's spans per doc_id (addresses made whole), from `cache` when it has them."""
    done = {
        (r := json.loads(line))["doc_id"]: [Span(*s) for s in r["spans"]]
        for line in (cache.read_text().split("\n") if cache.exists() else [])
        if line.strip()
    }
    todo = [r for r in rows if r["doc_id"] not in done]
    if todo:
        from nerd.model import NerdModel

        from cipher.schemas._base.common import ModelDevice

        net = NerdModel(str(model_dir.expanduser()), device=ModelDevice("cuda"))
        with cache.open("a") as f:
            for i in tqdm(range(0, len(todo), 256), desc=f"predicting {cache.stem}"):
                batch = todo[i : i + 256]
                for row, found in zip(batch, net.infer_batch([r["text"] for r in batch]), strict=True):
                    spans = whole_addresses(
                        row["text"],
                        [Span(s.start_offset, s.end_offset, s.label) for s in found if s.label in LABELS],
                    )
                    done[row["doc_id"]] = spans
                    f.write(json.dumps({"doc_id": row["doc_id"], "spans": [_flat(s) for s in spans]}) + "\n")
    return done


def corrected(row_spans: list[Span], items: list[Disagreement], verdicts: dict[str, dict]) -> list[Span]:
    """`row_spans` with each judged disagreement replaced by the reviewer's choice."""
    spans = list(row_spans)
    for item in items:
        verdict = verdicts.get(item.key)
        if not verdict or verdict["choice"] not in ("second", "neither"):
            continue
        spans = [s for s in spans if s not in item.labelled]
        for new in (Span(*flat) for flat in verdict["spans"]):
            if not any(new.start < o.end and o.start < new.end for o in spans):
                spans.append(new)
    return sorted(spans, key=lambda s: (s.start, s.end))


async def review_file(
    source: Path,
    *,
    client: AsyncOpenAI | None,
    model: str,
    model_dir: Path,
    out_dir: Path,
    orgs: frozenset[str],
    products: frozenset[str],
    kinds: dict[str, str],
    concurrency: int,
    max_chars: int,
) -> None:
    """Review one file's disagreements and write its corrected rows."""
    name = source.stem
    rows = [r for line in source.read_text().split("\n") if line.strip() and (r := json.loads(line)).get("kept", True)]
    rows = [r for r in rows if "text" in r]
    labelled = {r["doc_id"]: labels_of(r, orgs=orgs, products=products, kinds=kinds) for r in rows}
    predicted = predictions(rows, model_dir=model_dir, cache=out_dir / f"{name}.predicted.jsonl")
    found = {r["doc_id"]: disagreements(labelled[r["doc_id"]], predicted[r["doc_id"]]) for r in rows}
    kinds_seen = Counter(
        "missed" if not d.predicted else "extra" if not d.labelled else "differs" for ds in found.values() for d in ds
    )
    total = sum(kinds_seen.values())
    print(f"{name}: {len(rows)} texts, {total} disagreements {dict(kinds_seen)}")
    if client is None:
        return
    decisions_path = out_dir / f"{name}.decisions.jsonl"
    verdicts: dict[str, dict[str, dict]] = {}
    for line in decisions_path.read_text().split("\n") if decisions_path.exists() else []:
        if line.strip():
            d = json.loads(line)
            verdicts.setdefault(d["doc_id"], {})[d["key"]] = d
    system = INSTRUCTIONS.format(guide=GUIDE.read_text())
    limit = asyncio.Semaphore(concurrency)
    texts = {r["doc_id"]: r["text"] for r in rows}
    with decisions_path.open("a") as f:

        async def one(doc_id: str, item: Disagreement) -> None:
            text = texts[doc_id]
            async with limit:
                verdict = await agreed(client, model=model, system=system, text=text, item=item)
            choice = verdict.choice if verdict else "split"
            if verdict is None or verdict.choice == "first":
                spans = list(item.labelled)
            elif verdict.choice == "second":
                spans = list(item.predicted)
            else:
                spans = located(text, start=item.start, end=item.end, entities=verdict.entities)
                if spans is None:
                    return
            if choice in ("second", "neither"):
                spans = [s for s in spans if not _NOT_A_NAME.search(text[s.start : s.end])]
            record = {
                "doc_id": doc_id,
                "key": item.key,
                "choice": choice,
                "labelled": [[text[s.start : s.end], s.label] for s in item.labelled],
                "predicted": [[text[s.start : s.end], s.label] for s in item.predicted],
                "spans": [_flat(s) for s in spans],
            }
            verdicts.setdefault(doc_id, {})[item.key] = record
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

        todo = [
            (doc_id, item)
            for doc_id, items in found.items()
            for item in items
            if item.key not in verdicts.get(doc_id, {}) and item.end - item.start <= max_chars
        ]
        await tqdm.gather(*(one(doc_id, item) for doc_id, item in todo), desc=f"judging {name}")
    choices = Counter(v["choice"] for vs in verdicts.values() for v in vs.values())
    print(f"{name}: verdicts {dict(choices)}")
    with (out_dir / f"{name}.jsonl").open("w") as f:
        for row in rows:
            spans = corrected(labelled[row["doc_id"]], found[row["doc_id"]], verdicts.get(row["doc_id"], {}))
            out = {**row, "spans": [{"start": s.start, "end": s.end, "label": s.label} for s in spans]}
            f.write(json.dumps(out, ensure_ascii=False) + "\n")


async def main_async(args: argparse.Namespace) -> None:
    """Review every source file."""
    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    client = (
        None
        if args.dry_run
        else AsyncOpenAI(base_url=os.environ["LLM__BASE_URL"], api_key=os.environ.get("VLLM_API_KEY") or "local")
    )
    orgs = frozenset(json.loads(args.orgs.read_text())) if args.orgs else frozenset()
    products = frozenset(json.loads(args.products.read_text())) if args.products else frozenset()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for source in args.sources:
        await review_file(
            source,
            client=client,
            model=os.environ.get("LLM__MODEL", ""),
            model_dir=args.model_dir,
            out_dir=args.out_dir,
            orgs=orgs,
            products=products,
            kinds=read_kinds(args.org_kinds),
            concurrency=args.concurrency,
            max_chars=args.max_chars,
        )


def main() -> None:
    """Parse arguments and review."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sources", type=Path, nargs="+", help="JSONL rows with doc_id, text and spans")
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--orgs", type=Path, help="the --orgs given to synth.py bio for these rows")
    parser.add_argument("--products", type=Path, help="the --products given to synth.py bio")
    parser.add_argument("--org-kinds", type=Path, help="the --org-kinds given to synth.py bio")
    parser.add_argument("--concurrency", type=int, default=16)
    parser.add_argument("--max-chars", type=int, default=400, help="skip disagreements longer than this")
    parser.add_argument("--dry-run", action="store_true", help="count disagreements only")
    asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    main()
