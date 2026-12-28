"""Gold texts for nerd, reviewed in the CIPHER app.

* ``select`` -- pick emails from a dataset by Gmail category (``SHARES``: mostly personal mail, then
  receipts / updates, a few promotions; spam and uncategorised mail left out), always keeping texts an
  analyst already corrected or checked, and copy their files into a folder to load as a sample dataset.
  In the app, review each text of the sample per ``labeling-guide.md`` (fix, add, remove mentions),
  then press "Mark mentions checked".
* ``export`` -- the sample dataset's checked texts -> JSONL
  ``{doc_id, dataset, stratum, text, spans: [{start, end, label}]}``. Real data: keep it under ``~/data``.
* ``score`` -- run nerd over the gold texts the way the pipeline does (whole text, addresses made whole) and report
  exact and overlapping-span precision/recall/F1 per label, or score another JSONL of predicted
  spans (an LLM labeller) with ``--predictions``.

Run from ``backend/`` with the dev ``.env``::

    uv run --no-sync python analytics/nerd/scripts/gold.py select --dataset rag --n 200
    uv run --no-sync cipher create-dataset nerd-gold
    uv run --no-sync cipher load-files ~/data/ner/gold/sample --dataset-name nerd-gold
    uv run --no-sync cipher extract-text --dataset-name nerd-gold   # texts and mentions are shared with rag
    uv run --no-sync python analytics/nerd/scripts/gold.py export --dataset nerd-gold
    uv run --no-sync python analytics/nerd/scripts/gold.py score --model-dir $MODEL_DIR/nerd-canon-v3
"""

import argparse
import asyncio
import json
import shutil
from collections import Counter
from pathlib import Path

from sqlalchemy import text as sql

from cipher.orchestration.session import get_session_context
from cipher.utils.models import ModelFile, model_path

GOLD_DIR = Path.home() / "data" / "ner" / "gold"
LABELS = {
    ("PERSON", "name"): "person.name",
    ("ORGANIZATION", "name"): "organization.name",
    ("PRODUCT", "name"): "product.name",
    ("LOCATION", "name"): "location.name",
    ("LOCATION", "address"): "location.address",
}
# Gmail's category (file.source_tags) -> sample group, and each group's share of the sample.
_STRATUM_SQL = """
    case when f.source_tags ? 'personal' then 'personal'
         when f.source_tags ?| array['updates', 'purchases', 'bills', 'travel'] then 'transactional'
         when f.source_tags ?| array['promotions', 'social', 'forums'] then 'marketing'
         else 'other' end"""
SHARES = {"personal": 0.60, "transactional": 0.25, "marketing": 0.15}

_ANNOTATED_SQL = """(t.date_mentions_checked is not null or exists (
    select 1 from mention m where m.mentioned_type = 'EXTRACTED_TEXT' and m.mentioned_id = t.id and m.extractor = 'manual'))"""

_SELECT_SQL = f"""
select distinct on (t.id) f.uri, {_STRATUM_SQL} as stratum, {_ANNOTATED_SQL} as annotated, md5(f.id || :seed) as draw
from extracted_text t join file f on f.text_id = t.id join dataset d on d.id = f.dataset_id
where d.name = :dataset and f.filetype = any(:filetypes)
  and ({_ANNOTATED_SQL} or (length(t.content) between :min_chars and :max_chars and not f.message_states ? 'spam'))
order by t.id, f.id
"""

_TEXTS_SQL = f"""
select f.id, t.content, d.name as dataset, {_STRATUM_SQL} as stratum from extracted_text t
join file f on f.text_id = t.id join dataset d on d.id = f.dataset_id
where d.name = :dataset and t.date_mentions_checked is not null
"""

_MENTIONS_SQL = """
select f.id, m.start_offset, m.end_offset, m.entity_type, m.entity_attribute
from file f join mention m on m.mentioned_id = f.text_id and (m.file_id is null or m.file_id = f.id)
where f.id = any(:file_ids) and m.mentioned_type = 'EXTRACTED_TEXT' and m.start_offset is not null
  and m.entity_type in ('PERSON', 'ORGANIZATION', 'PRODUCT', 'LOCATION') and m.entity_attribute in ('name', 'address')
"""


async def select(*, dataset: str, n: int, seed: str, filetypes: list[str], out: Path) -> None:
    """Copy `n` texts' files into `out` (load it as the sample dataset): every annotated text, then by `SHARES`."""
    async with get_session_context() as session:
        rows = (
            await session.execute(
                sql(_SELECT_SQL),
                {"dataset": dataset, "filetypes": filetypes, "min_chars": 200, "max_chars": 20000, "seed": seed},
            )
        ).all()
    chosen = [(uri, stratum) for uri, stratum, annotated, _ in rows if annotated]
    for stratum, share in SHARES.items():
        room = round(n * share) - sum(1 for _, s in chosen if s == stratum)
        pool = sorted((draw, uri) for uri, s, annotated, draw in rows if s == stratum and not annotated)
        chosen += [(uri, stratum) for _, uri in pool[: max(room, 0)]]
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise SystemExit(f"{out} is not empty: move the old sample away first")
    for uri, _ in chosen:
        if not uri.startswith("file://"):
            raise SystemExit(f"Only local files can be copied: {uri}")
        source = Path(uri.removeprefix("file://"))
        target = out / source.name
        if target.exists():  # same filename from another folder: keep both
            target = out / f"{source.stem}-{len(list(out.iterdir()))}{source.suffix}"
        shutil.copy2(source, target)
    annotated = sum(1 for *_, a, _ in rows if a)
    print(f"{len(chosen)} files ({dict(Counter(s for _, s in chosen))}; {annotated} annotated) -> {out}")


async def export(*, dataset: str, out: Path) -> None:
    """A dataset's checked texts ("Mark mentions checked" in the app) and their mentions -> gold JSONL."""
    async with get_session_context() as session:
        texts = (await session.execute(sql(_TEXTS_SQL), {"dataset": dataset})).all()
        if not texts:
            raise SystemExit(f"No texts in {dataset} are marked mentions checked")
        mentions = (await session.execute(sql(_MENTIONS_SQL), {"file_ids": [row[0] for row in texts]})).all()
    spans: dict[str, set[tuple[int, int, str]]] = {}
    for file_id, start, end, entity_type, attribute in mentions:
        spans.setdefault(file_id, set()).add((start, end, LABELS[(entity_type, attribute)]))
    with out.open("w") as f:
        for file_id, content, dataset_name, stratum in texts:
            doc_spans = [{"start": s, "end": e, "label": label} for s, e, label in sorted(spans.get(file_id, ()))]
            row = {"doc_id": file_id, "dataset": dataset_name, "stratum": stratum, "text": content, "spans": doc_spans}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(texts)} texts, {sum(len(v) for v in spans.values())} spans -> {out}")


_PRODUCT_AS_ORGANIZATION = {"product.name": "organization.name"}


def _read_spans(path: Path, *, product_as_organization: bool = False) -> dict[str, set[tuple[int, int, str]]]:
    fold = _PRODUCT_AS_ORGANIZATION if product_as_organization else {}
    rows = (json.loads(line) for line in path.read_text().split("\n") if line.strip())
    return {r["doc_id"]: {(s["start"], s["end"], fold.get(s["label"], s["label"])) for s in r["spans"]} for r in rows}


def _predict(
    *, gold: Path, model_dir: str, device: str, product_as_organization: bool = False
) -> dict[str, set[tuple[int, int, str]]]:
    from nerd.model import NerdModel

    from cipher.orchestration.extract_entities import whole_addresses
    from cipher.schemas._base.common import ModelDevice

    rows = [json.loads(line) for line in gold.read_text().split("\n") if line.strip()]
    model = NerdModel(str(Path(model_dir).expanduser()), device=ModelDevice(device))
    predicted = [
        whole_addresses(r["text"], spans)
        for r, spans in zip(rows, model.infer_batch([r["text"] for r in rows]), strict=True)
    ]
    fold = _PRODUCT_AS_ORGANIZATION if product_as_organization else {}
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


def score(
    *, gold_path: Path, predicted: dict[str, set[tuple[int, int, str]]], product_as_organization: bool = False
) -> None:
    """Exact and overlap P/R/F1 per label; boundary errors are spans that overlap but don't match.

    With `product_as_organization`, gold products count as organizations too (as the predictions do).
    """
    gold = _read_spans(gold_path, product_as_organization=product_as_organization)
    labels = [label for label in LABELS.values() if not (product_as_organization and label in _PRODUCT_AS_ORGANIZATION)]
    for label in [*labels, "all"]:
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
    pick.add_argument("--out", type=Path, default=GOLD_DIR / "sample")
    dump = commands.add_parser("export")
    dump.add_argument("--dataset", default="nerd-gold")
    dump.add_argument("--out", type=Path, default=GOLD_DIR / "gold.jsonl")
    rate = commands.add_parser("score")
    rate.add_argument("--gold", type=Path, default=GOLD_DIR / "gold.jsonl")
    rate.add_argument("--model-dir", default=model_path(ModelFile.NERD))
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
                out=args.out,
            )
        )
    elif args.command == "export":
        asyncio.run(export(dataset=args.dataset, out=args.out))
    else:
        predicted = (
            _read_spans(args.predictions, product_as_organization=args.product_as_organization)
            if args.predictions
            else _predict(
                gold=args.gold,
                model_dir=args.model_dir,
                device=args.device,
                product_as_organization=args.product_as_organization,
            )
        )
        score(gold_path=args.gold, predicted=predicted, product_as_organization=args.product_as_organization)


if __name__ == "__main__":
    main()
