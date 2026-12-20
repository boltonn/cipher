"""Gold texts for nerd, reviewed in the CIPHER app.

* ``select`` -- pick texts from a dataset, stratified by shape (newsletters with footers, reply
  chains, tables/forms, other), and write a checklist of app links. Review each text in the app
  per ``labeling-guide.md`` (fix, add, remove mentions), then tick its line.
* ``export`` -- ticked texts -> JSONL ``{doc_id, dataset, stratum, text, spans: [{start, end, label}]}``.
  Real data: keep it under ``~/data``, never in the repo.
* ``score`` -- run nerd over the gold texts the way the pipeline does (whole text) and report
  exact and overlapping-span precision/recall/F1 per label, or score another JSONL of predicted
  spans (an LLM labeller) with ``--predictions``.

Run from ``backend/`` with the dev ``.env``::

    uv run --no-sync python analytics/nerd/scripts/gold.py select --dataset rag --n 200
    uv run --no-sync python analytics/nerd/scripts/gold.py export
    uv run --no-sync python analytics/nerd/scripts/gold.py score --model-dir ~/models/nerd/nerd-canon-v3
"""

import argparse
import asyncio
import json
import re
from collections import Counter
from pathlib import Path

from sqlalchemy import text as sql

from cipher.orchestration.session import get_session_context

GOLD_DIR = Path.home() / "data" / "ner" / "gold"
LABELS = {
    ("PERSON", "name"): "person.name",
    ("ORGANIZATION", "name"): "organization.name",
    ("LOCATION", "name"): "location.name",
    ("LOCATION", "address"): "location.address",
}
STRATA = ("footer", "conversation", "table", "other")
_LINE = re.compile(r"^- \[([ xX])\] .*?files/([0-9a-f-]{36})\b.*?stratum=(\w+)")

_SELECT_SQL = """
with texts as (
  select distinct on (t.id) f.id as file_id, t.content,
    case when t.content ~* 'unsubscribe' then 'footer'
         when t.content ~ '(wrote:|\\nFrom: )' then 'conversation'
         when length(t.content) - length(replace(t.content, '|', '')) > 40 then 'table'
         else 'other' end as stratum
  from extracted_text t join file f on f.text_id = t.id join dataset d on d.id = f.dataset_id
  where d.name = :dataset and f.filetype = any(:filetypes) and length(t.content) between :min_chars and :max_chars
  order by t.id, f.id
)
select file_id, stratum from (
  select file_id, stratum, row_number() over (partition by stratum order by md5(file_id || :seed)) as rank from texts
) ranked where rank <= :per_stratum order by stratum, rank
"""

_TEXTS_SQL = """
select f.id, t.content, d.name as dataset from extracted_text t
join file f on f.text_id = t.id join dataset d on d.id = f.dataset_id where f.id = any(:file_ids)
"""

_MENTIONS_SQL = """
select f.id, m.start_offset, m.end_offset, m.entity_type, m.entity_attribute
from file f join mention m on m.mentioned_id = f.text_id and (m.file_id is null or m.file_id = f.id)
where f.id = any(:file_ids) and m.mentioned_type = 'EXTRACTED_TEXT' and m.start_offset is not null
  and m.entity_type in ('PERSON', 'ORGANIZATION', 'LOCATION') and m.entity_attribute in ('name', 'address')
"""


async def select(*, dataset: str, n: int, seed: str, filetypes: list[str], app_url: str, out: Path) -> None:
    """Write a checklist of `n` texts, an equal share per stratum."""
    async with get_session_context() as session:
        rows = (
            await session.execute(
                sql(_SELECT_SQL),
                {
                    "dataset": dataset,
                    "filetypes": filetypes,
                    "min_chars": 200,
                    "max_chars": 20000,
                    "seed": seed,
                    "per_stratum": -(-n // len(STRATA)),
                },
            )
        ).all()
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# nerd gold: {dataset}",
        "",
        "Review each text in the app per analytics/nerd/labeling-guide.md, then tick it ([x]).",
        "",
    ]
    lines += [f"- [ ] {app_url}/files/{file_id} stratum={stratum}" for file_id, stratum in rows]
    out.write_text("\n".join(lines) + "\n")
    print(f"{len(rows)} texts ({dict(Counter(s for _, s in rows))}) -> {out}")


async def export(*, checklist: Path, out: Path, include_unticked: bool = False) -> None:
    """Ticked checklist texts (or all of them, for labelling runs) and their mentions -> gold JSONL."""
    lines = (m for line in checklist.read_text().splitlines() if (m := _LINE.match(line)))
    ticked = {m.group(2): m.group(3) for m in lines if include_unticked or m.group(1) != " "}
    if not ticked:
        raise SystemExit(f"No ticked texts in {checklist}")
    async with get_session_context() as session:
        params = {"file_ids": list(ticked)}
        texts = (await session.execute(sql(_TEXTS_SQL), params)).all()
        mentions = (await session.execute(sql(_MENTIONS_SQL), params)).all()
    spans: dict[str, set[tuple[int, int, str]]] = {}
    for file_id, start, end, entity_type, attribute in mentions:
        spans.setdefault(file_id, set()).add((start, end, LABELS[(entity_type, attribute)]))
    with out.open("w") as f:
        for file_id, content, dataset in texts:
            doc_spans = [{"start": s, "end": e, "label": label} for s, e, label in sorted(spans.get(file_id, ()))]
            row = {
                "doc_id": file_id,
                "dataset": dataset,
                "stratum": ticked[file_id],
                "text": content,
                "spans": doc_spans,
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(texts)} texts, {sum(len(v) for v in spans.values())} spans -> {out}")


def _read_spans(path: Path) -> dict[str, set[tuple[int, int, str]]]:
    rows = (json.loads(line) for line in path.read_text().split("\n") if line.strip())
    return {r["doc_id"]: {(s["start"], s["end"], s["label"]) for s in r["spans"]} for r in rows}


def _predict(
    *, gold: Path, model_dir: str, device: str, product_as_organization: bool = False
) -> dict[str, set[tuple[int, int, str]]]:
    from nerd.model import NerdModel

    from cipher.schemas._base.common import ModelDevice

    rows = [json.loads(line) for line in gold.read_text().split("\n") if line.strip()]
    model = NerdModel(str(Path(model_dir).expanduser()), device=ModelDevice(device))
    predicted = model.infer_batch([r["text"] for r in rows])
    fold = {"product.name": "organization.name"} if product_as_organization else {}
    return {
        r["doc_id"]: {
            (s.start_offset, s.end_offset, fold.get(s.label, s.label))
            for s in spans
            if fold.get(s.label, s.label) in LABELS.values()
        }
        for r, spans in zip(rows, predicted, strict=True)
    }


def _f1(*, matched_pred: int, matched_gold: int, n_pred: int, n_gold: int) -> str:
    p, r = matched_pred / n_pred if n_pred else 0.0, matched_gold / n_gold if n_gold else 0.0
    return f"P {p:.3f}  R {r:.3f}  F1 {2 * p * r / (p + r) if p + r else 0.0:.3f}"


def score(*, gold_path: Path, predicted: dict[str, set[tuple[int, int, str]]]) -> None:
    """Exact and overlap P/R/F1 per label; boundary errors are spans that overlap but don't match."""
    gold = _read_spans(gold_path)
    for label in [*LABELS.values(), "all"]:
        exact = overlap_p = overlap_g = n_pred = n_gold = 0
        for doc_id, g_all in gold.items():
            g = {s for s in g_all if label in ("all", s[2])}
            p = {s for s in predicted.get(doc_id, set()) if label in ("all", s[2])}
            n_gold, n_pred, exact = n_gold + len(g), n_pred + len(p), exact + len(g & p)
            overlap_p += sum(any(a < e and s < b and lp == lg for s, e, lg in g) for a, b, lp in p)
            overlap_g += sum(any(a < e and s < b and lp == lg for a, b, lp in p) for s, e, lg in g)
        print(
            f"{label:18} gold {n_gold:5}  pred {n_pred:5}  "
            f"exact {_f1(matched_pred=exact, matched_gold=exact, n_pred=n_pred, n_gold=n_gold)}  "
            f"overlap {_f1(matched_pred=overlap_p, matched_gold=overlap_g, n_pred=n_pred, n_gold=n_gold)}  "
            f"boundary errors {overlap_g - exact}"
        )


def main() -> None:
    """Parse the subcommand and run it."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    pick = commands.add_parser("select")
    pick.add_argument("--dataset", required=True)
    pick.add_argument("--n", type=int, default=200)
    pick.add_argument("--seed", default="gold-v1")
    pick.add_argument("--filetypes", nargs="+", default=["eml", "msg"])
    pick.add_argument("--app-url", default="http://localhost:3000")
    pick.add_argument("--out", type=Path, default=GOLD_DIR / "checklist.md")
    dump = commands.add_parser("export")
    dump.add_argument("--checklist", type=Path, default=GOLD_DIR / "checklist.md")
    dump.add_argument("--out", type=Path, default=GOLD_DIR / "gold.jsonl")
    dump.add_argument("--all", action="store_true", help="unticked texts too (their spans are unreviewed)")
    rate = commands.add_parser("score")
    rate.add_argument("--gold", type=Path, default=GOLD_DIR / "gold.jsonl")
    rate.add_argument("--model-dir", default=str(Path.home() / "models" / "nerd" / "nerd-canon-v3"))
    rate.add_argument("--device", default="cuda", choices=["cpu", "cuda"])
    rate.add_argument("--predictions", type=Path, default=None, help="score this JSONL instead of running nerd")
    rate.add_argument(
        "--product-as-organization", action="store_true", help="count product predictions as organizations"
    )
    args = parser.parse_args()

    if args.command == "select":
        asyncio.run(
            select(
                dataset=args.dataset,
                n=args.n,
                seed=args.seed,
                filetypes=args.filetypes,
                app_url=args.app_url,
                out=args.out,
            )
        )
    elif args.command == "export":
        asyncio.run(export(checklist=args.checklist, out=args.out, include_unticked=args.all))
    else:
        predicted = (
            _read_spans(args.predictions)
            if args.predictions
            else _predict(
                gold=args.gold,
                model_dir=args.model_dir,
                device=args.device,
                product_as_organization=args.product_as_organization,
            )
        )
        score(gold_path=args.gold, predicted=predicted)


if __name__ == "__main__":
    main()
